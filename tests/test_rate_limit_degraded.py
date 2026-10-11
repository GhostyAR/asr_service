"""Integration tests for M4's degraded mode (in-process fallback limiter).

Forces the real breaker into play by pointing REDIS_URL at a closed port:
every limiter op fails instantly (connection-refused), so every request
is counted by the InProcessRateLimiter and responses carry
X-RateLimit-Degraded: true.
"""
import io

import pytest
import pytest_asyncio

import app.core.redis as redis_module
import app.services.rate_limiter as rate_limiter_module
from app.core.config import settings
from app.core.security import create_access_token


@pytest_asyncio.fixture(autouse=True)
async def degraded_redis(monkeypatch):
    """Real Redis client aimed at a dead port; fresh fallback state."""
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    redis_module._client = None
    redis_module._breaker = None
    monkeypatch.setattr(
        rate_limiter_module, "_FALLBACK", rate_limiter_module.InProcessRateLimiter()
    )
    await redis_module.init_redis()
    yield
    await redis_module.close_redis()


def auth_headers(user) -> dict:  # same helper as test_rate_limit.py, kept local
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"
    }


@pytest.mark.asyncio
async def test_degraded_uploads_still_enforced(client, test_user, fake_object_store):
    file_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    for _ in range(settings.RATE_LIMIT_HEAVY_PER_MIN):
        resp = await client.post(
            "/api/v1/uploads/upload",
            headers=auth_headers(test_user),
            files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
        )
        assert resp.status_code == 201  # fallback passed the request through
        assert resp.headers["x-ratelimit-limit"] == str(settings.RATE_LIMIT_HEAVY_PER_MIN)
        assert resp.headers["x-ratelimit-degraded"] == "true"

    eleventh = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
    )

    assert eleventh.status_code == 429
    assert eleventh.json() == {"detail": "Rate limit exceeded"}
    assert eleventh.headers["x-ratelimit-limit"] == str(settings.RATE_LIMIT_HEAVY_PER_MIN)
    assert eleventh.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(eleventh.headers["retry-after"]) <= 60
    assert eleventh.headers["x-ratelimit-degraded"] == "true"


@pytest.mark.asyncio
async def test_degraded_read_headers(client, test_user):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == str(settings.RATE_LIMIT_READ_PER_MIN)
    assert resp.headers["x-ratelimit-degraded"] == "true"


@pytest.mark.asyncio
async def test_degraded_raw_route_headers(client, test_user):
    # Raw-Response routes merge rl.headers() themselves (M3); the degraded
    # flag must reach them through the result object, with no code change.
    resp = await client.get(
        "/api/v1/requests/statuses", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == str(settings.RATE_LIMIT_READ_PER_MIN)
    assert resp.headers["x-ratelimit-degraded"] == "true"

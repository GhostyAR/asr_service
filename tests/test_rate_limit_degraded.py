"""Integration tests for the M4 in-process fallback limiter (degraded mode).

Redis lives one container hop away, so the dead-Redis condition is a
monkeypatched REDIS_URL in a dockerized subnet the test app cannot
reach — execute_redis fails fast, trips the breaker, and the limiter
falls back to in-process counting.
"""
import io

import pytest
import pytest_asyncio

import app.core.redis as redis_module
import app.services.rate_limiter as rate_limiter_module
from app.core.breaker import BreakerState
from app.core.config import settings
from app.core.security import create_access_token


@pytest_asyncio.fixture(autouse=True)
async def dead_redis(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "redis://192.0.2.1:6379/0")
    monkeypatch.setattr(settings, "BREAKER_FAILURE_THRESHOLD", 2)
    redis_module._client = None
    redis_module._breaker = None
    await redis_module.init_redis()
    yield
    await redis_module.close_redis()


@pytest_asyncio.fixture(autouse=True)
async def fresh_fallback():
    rate_limiter_module._FALLBACK._windows.clear()
    yield
    rate_limiter_module._FALLBACK._windows.clear()


def auth_headers(user) -> dict:  # same helper as test_rate_limit.py, kept local
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"
    }


@pytest.mark.asyncio
async def test_breaker_trips_on_unreachable_redis_and_flags_degraded(client, test_user):
    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        resp = await client.get("/api/v1/auth/me", headers=auth_headers(test_user))
        assert resp.status_code == 200
        assert resp.headers["x-ratelimit-degraded"] == "true"
    assert redis_module.get_breaker().state == BreakerState.OPEN


@pytest.mark.asyncio
async def test_degraded_429_keeps_retry_after_and_degraded_flag(
    client, test_user, fake_object_store
):
    file_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    for _ in range(10):
        resp = await client.post(
            "/api/v1/uploads/upload",
            headers=auth_headers(test_user),
            files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
        )
        assert resp.status_code == 201  # 10 heavy slots per minute
        assert resp.headers["x-ratelimit-degraded"] == "true"

    eleventh = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
    )

    assert eleventh.status_code == 429
    assert eleventh.headers["x-ratelimit-degraded"] == "true"
    assert eleventh.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(eleventh.headers["retry-after"]) <= 60


@pytest.mark.asyncio
async def test_degraded_raw_route_headers(client, test_user):
    # Raw-Response routes merge rl.headers() themselves (M3); the degraded
    # flag must reach them through the result object, with no code change.
    resp = await client.get(
        "/api/v1/requests/statuses", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert resp.headers["x-ratelimit-degraded"] == "true"


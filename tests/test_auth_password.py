"""Integration tests for PUT /api/v1/auth/password (M5).

Covers the invalidation contract (cache busts on successful change, survives
a failed one), the fresh-row rule (current_password is verified against a
DB fetch the route makes itself), and the heavy-tier wiring.
"""
import pytest
import pytest_asyncio

import app.core.redis as redis_module
from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.db.repositories.user_repo import UserRepository


@pytest_asyncio.fixture(autouse=True)
async def live_redis():
    """Real Redis for this module only; no leakage into other test files."""
    redis_module._client = None
    redis_module._breaker = None
    await redis_module.init_redis()
    await redis_module.get_redis().flushdb()
    yield
    await redis_module.close_redis()


@pytest.fixture
def db_query_counter(monkeypatch):
    """Count every UserRepository.get() call made through the app."""
    calls: list[str] = []
    original = UserRepository.get

    async def counting_get(self, id):
        calls.append(str(id))
        return await original(self, id)

    monkeypatch.setattr(UserRepository, "get", counting_get)
    return calls


def auth_headers(user) -> dict:
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"
    }


@pytest.mark.asyncio
async def test_change_password_success(client, test_user, db):
    headers = auth_headers(test_user)
    resp = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "testpassword", "new_password": "newpassword1"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"detail": "Password updated"}

    repo = UserRepository(db)
    user = await repo.get(str(test_user.id))
    assert verify_password("newpassword1", user.hashed_password)


@pytest.mark.asyncio
async def test_change_password_wrong_current(client, test_user, db):
    headers = auth_headers(test_user)
    resp = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "wrongpassword", "new_password": "newpassword1"},
    )
    assert resp.status_code == 400
    assert resp.json() == {"detail": "Incorrect password"}

    repo = UserRepository(db)
    user = await repo.get(str(test_user.id))
    assert verify_password("testpassword", user.hashed_password)  # unchanged


@pytest.mark.asyncio
async def test_relogin_with_new_password_only(client, test_user):
    headers = auth_headers(test_user)
    resp = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "testpassword", "new_password": "newpassword1"},
    )
    assert resp.status_code == 200

    old_login = await client.post(
        "/api/v1/auth/login",
        data={"username": "test@example.com", "password": "testpassword"},
    )
    assert old_login.status_code == 400
    new_login = await client.post(
        "/api/v1/auth/login",
        data={"username": "test@example.com", "password": "newpassword1"},
    )
    assert new_login.status_code == 200


@pytest.mark.asyncio
async def test_unauthenticated_change_rejected(client):
    resp = await client.put(
        "/api/v1/auth/password",
        json={"current_password": "testpassword", "new_password": "newpassword1"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_new_password_min_length_validated(client, test_user):
    headers = auth_headers(test_user)
    resp = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "testpassword", "new_password": "short"},
    )
    assert resp.status_code == 422  # UserCreate.password enforces min 8 too


@pytest.mark.asyncio
async def test_success_busts_cache_failed_change_does_not(
    client, test_user, db_query_counter
):
    headers = auth_headers(test_user)

    await client.get("/api/v1/auth/me", headers=headers)  # populate cache
    assert len(db_query_counter) == 1

    failed = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "wrongpassword", "new_password": "newpassword1"},
    )
    assert failed.status_code == 400
    assert len(db_query_counter) == 2  # the route's own fresh-row fetch

    await client.get("/api/v1/auth/me", headers=headers)
    assert len(db_query_counter) == 2  # failed change kept the cache warm

    ok = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "testpassword", "new_password": "newpassword1"},
    )
    assert ok.status_code == 200
    assert len(db_query_counter) == 3  # route's fresh-row fetch

    await client.get("/api/v1/auth/me", headers=headers)
    assert len(db_query_counter) == 4  # cache was busted: fresh DB hit


@pytest.mark.asyncio
async def test_heavy_tier_trips_at_11th_change(client, test_user):
    headers = auth_headers(test_user)
    body = {"current_password": "wrongpassword", "new_password": "newpassword1"}
    for _ in range(settings.RATE_LIMIT_HEAVY_PER_MIN):
        resp = await client.put("/api/v1/auth/password", headers=headers, json=body)
        assert resp.status_code == 400  # limiter passed the request through

    eleventh = await client.put("/api/v1/auth/password", headers=headers, json=body)
    assert eleventh.status_code == 429
    assert eleventh.json() == {"detail": "Rate limit exceeded"}
    assert eleventh.headers["x-ratelimit-limit"] == str(settings.RATE_LIMIT_HEAVY_PER_MIN)
    assert 1 <= int(eleventh.headers["retry-after"]) <= 60


@pytest.mark.asyncio
async def test_openapi_documents_error_statuses(client):
    schema = (await client.get("/openapi.json")).json()
    op = schema["paths"]["/api/v1/auth/password"]["put"]
    # 422 is auto-documented from the body model; 400/401/429 are declared.
    for status_code in ("400", "401", "422", "429"):
        assert status_code in op["responses"]

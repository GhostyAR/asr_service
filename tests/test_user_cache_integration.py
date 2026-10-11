"""Integration tests for the M5 cache-aside wiring in app/api/deps.py.

Tests that need Redis use the real compose Redis via the ``live_redis``
fixture (same pattern as test_rate_limit.py: init, flushdb, full teardown so
an initialized client never leaks into other files). DB-hit counting works by
wrapping UserRepository.get — get_current_user builds its UserRepository(db)
inline, so patching the class method is the only stable seam.
"""
import pytest
import pytest_asyncio

import app.core.redis as redis_module
from app.core.security import create_access_token
from app.db.repositories.user_repo import UserRepository


@pytest_asyncio.fixture
async def live_redis():
    """Real Redis for tests that request it; no leakage into other files."""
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
async def test_second_me_within_ttl_hits_cache(client, test_user, db_query_counter, live_redis):
    headers = auth_headers(test_user)

    first = await client.get("/api/v1/auth/me", headers=headers)
    assert first.status_code == 200
    assert first.json()["email"] == "test@example.com"
    assert len(db_query_counter) == 1  # miss: one DB lookup

    second = await client.get("/api/v1/auth/me", headers=headers)
    assert second.status_code == 200
    assert second.json()["email"] == "test@example.com"
    assert len(db_query_counter) == 1  # hit: no second DB hit within TTL


@pytest.mark.asyncio
async def test_dashboard_page_loads_through_cache(client, test_user, db_query_counter, live_redis):
    headers = auth_headers(test_user)

    first = await client.get("/dashboard", headers=headers)
    assert first.status_code == 200
    assert len(db_query_counter) == 1

    second = await client.get("/dashboard", headers=headers)
    assert second.status_code == 200
    assert len(db_query_counter) == 1  # template dependency served from cache


@pytest.mark.asyncio
async def test_no_redis_auth_passthrough(client, test_user, db_query_counter):
    # No live_redis here — Redis uninitialized (RedisNotInitialized), the
    # contract every other test file relies on: cache reads miss, DB serves.
    headers = auth_headers(test_user)
    first = await client.get("/api/v1/auth/me", headers=headers)
    assert first.status_code == 200
    second = await client.get("/api/v1/auth/me", headers=headers)
    assert second.status_code == 200
    assert len(db_query_counter) == 2  # both requests hit the DB


@pytest.mark.asyncio
async def test_missing_user_not_cached(client, live_redis, db_query_counter):
    # A token for a user id that isn't in the DB: 401 both times, and the
    # negative result is never cached.
    headers = {
        "Authorization": "Bearer "
        + create_access_token(data={"sub": "22222222-2222-2222-2222-222222222222"})
    }
    for _ in range(2):
        resp = await client.get("/api/v1/auth/me", headers=headers)
        assert resp.status_code == 401
    assert len(db_query_counter) == 2  # both looked up, none cached

"""Unit tests for the M5 user cache helper.

Runs against a FakeRedis patched in place of app.core.redis's real client:
cache.py only touches three ops (get/set/delete), so the fake is three
methods. The patched seam is ``app.services.cache.execute_redis`` — cache.py
imports it into its own namespace, so the monkeypatch must target the cache
module, not app.core.redis.
"""
import datetime
import uuid

import pytest
from redis.exceptions import RedisError

import app.services.cache as cache_module
from app.core.config import settings
from app.core.redis import RedisUnavailable
from app.schemas.user import UserRead
from app.services.cache import (
    cache_user,
    get_cached_user,
    invalidate_user,
    user_cache_key,
)


class FakeRedis:
    """In-memory stand-in covering exactly the three ops cache.py uses."""

    def __init__(self):
        self.data: dict[str, tuple[str, int | None]] = {}  # key -> (value, ex)

    async def get(self, key):
        entry = self.data.get(key)
        return None if entry is None else entry[0]

    async def set(self, key, value, ex=None):
        self.data[key] = (value, ex)

    async def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
def fake_redis(monkeypatch):
    """Patch cache.execute_redis to run ops against a FakeRedis."""
    fake = FakeRedis()

    async def fake_execute(op):
        return await op(fake)

    monkeypatch.setattr(cache_module, "execute_redis", fake_execute)
    return fake


@pytest.fixture
def broken_redis(monkeypatch):
    """Patch cache.execute_redis to always raise (breaker open / Redis dead)."""

    async def failing_execute(op):
        raise RedisUnavailable("Redis circuit breaker is open")

    monkeypatch.setattr(cache_module, "execute_redis", failing_execute)


@pytest.fixture
def command_error_redis(monkeypatch):
    """Patch cache.execute_redis to raise a command error (e.g. WRONGTYPE).

    execute_redis deliberately re-raises command errors unchanged (they never
    trip the breaker), so the cache helper must degrade on them itself.
    """

    async def failing_execute(op):
        raise RedisError(
            "WRONGTYPE Operation against a key holding the wrong kind of value"
        )

    monkeypatch.setattr(cache_module, "execute_redis", failing_execute)


def make_user_read() -> UserRead:
    # id must be a real v4 UUID: UserRead.id is pydantic's UUID4, which
    # rejects other UUID versions.
    return UserRead(
        id=uuid.uuid4(),
        email="cached@example.com",
        is_active=True,
        created_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
    )


# NOTE: no asyncio_mode=auto in this repo (no pytest.ini/pyproject.toml), so
# every async test needs the explicit @pytest.mark.asyncio marker — bare
# async def tests are silently skipped in strict mode.


@pytest.mark.asyncio
async def test_key_shape():
    assert user_cache_key("abc") == "user:abc"


@pytest.mark.asyncio
async def test_get_on_empty_store_is_miss(fake_redis):
    assert await get_cached_user("nope") is None


@pytest.mark.asyncio
async def test_cache_roundtrip(fake_redis):
    user = make_user_read()
    await cache_user(user)
    got = await get_cached_user(str(user.id))
    assert got == user


@pytest.mark.asyncio
async def test_cache_user_accepts_orm_shaped_object(fake_redis):
    # Duck-typed: any object with the UserRead fields (from_attributes).
    user_id = uuid.uuid4()

    class OrmShaped:
        id = user_id
        email = "cached@example.com"
        is_active = True
        created_at = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)

    await cache_user(OrmShaped())
    assert await get_cached_user(str(user_id)) is not None


@pytest.mark.asyncio
async def test_cache_user_uses_configured_ttl(fake_redis):
    user = make_user_read()
    await cache_user(user)
    _, ex = fake_redis.data[user_cache_key(str(user.id))]
    assert ex == settings.USER_CACHE_TTL_SECONDS


@pytest.mark.asyncio
async def test_invalidate_user_removes_entry(fake_redis):
    user = make_user_read()
    await cache_user(user)
    await invalidate_user(str(user.id))
    assert await get_cached_user(str(user.id)) is None


@pytest.mark.asyncio
async def test_malformed_payload_treated_as_miss(fake_redis):
    # Stale-format entry surviving across a deploy must degrade to a miss,
    # never raise into the auth dependency.
    fake_redis.data[user_cache_key("u1")] = ("not json", None)
    assert await get_cached_user("u1") is None


@pytest.mark.asyncio
async def test_get_degraded_returns_miss(broken_redis):
    assert await get_cached_user("u1") is None


@pytest.mark.asyncio
async def test_cache_user_degraded_skips_write(broken_redis):
    await cache_user(make_user_read())  # must not raise


@pytest.mark.asyncio
async def test_invalidate_user_degraded_skips(broken_redis):
    await invalidate_user("u1")  # must not raise


@pytest.mark.asyncio
async def test_command_error_degrades_to_miss(command_error_redis):
    assert await get_cached_user("u1") is None


@pytest.mark.asyncio
async def test_command_error_skips_write(command_error_redis):
    await cache_user(make_user_read())  # must not raise


@pytest.mark.asyncio
async def test_command_error_skips_invalidate(command_error_redis):
    await invalidate_user("u1")  # must not raise

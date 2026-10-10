"""Unit tests for the Redis client lifecycle. No live Redis needed —
redis.asyncio.Redis is lazy and does not connect on instantiation."""
import pytest

import app.core.redis as redis_module
from app.core.config import settings


@pytest.fixture(autouse=True)
def fresh_client():
    """Start and end every test uninitialized, regardless of test order."""
    redis_module._client = None
    yield
    redis_module._client = None


def test_get_redis_before_init_raises():
    with pytest.raises(RuntimeError):
        redis_module.get_redis()


@pytest.mark.asyncio
async def test_init_redis_configures_pool():
    client = await redis_module.init_redis()
    kwargs = client.connection_pool.connection_kwargs
    expected_timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
    assert kwargs["socket_timeout"] == pytest.approx(expected_timeout)
    assert kwargs["socket_connect_timeout"] == pytest.approx(expected_timeout)
    assert kwargs["decode_responses"] is True


@pytest.mark.asyncio
async def test_init_redis_is_idempotent():
    c1 = await redis_module.init_redis()
    c2 = await redis_module.init_redis()
    assert c1 is c2


@pytest.mark.asyncio
async def test_close_redis_resets_state():
    await redis_module.init_redis()
    await redis_module.close_redis()
    with pytest.raises(RuntimeError):
        redis_module.get_redis()

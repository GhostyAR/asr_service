"""Unit tests for the Redis client lifecycle. No live Redis needed —
redis.asyncio.Redis is lazy and does not connect on instantiation."""
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

import app.core.redis as redis_module
from app.core.config import settings
from app.core.breaker import BreakerState
from app.core.redis import RedisNotInitialized, RedisUnavailable, execute_redis, get_breaker, init_redis


@pytest.fixture(autouse=True)
def fresh_client():
    """Start and end every test uninitialized, regardless of test order."""
    redis_module._client = None
    redis_module._breaker = None
    yield
    redis_module._client = None
    redis_module._breaker = None


def test_get_redis_before_init_raises():
    with pytest.raises(RuntimeError):
        redis_module.get_redis()


@pytest.mark.asyncio
async def test_execute_redis_before_init_raises_redis_unavailable():
    # The breaker lives and dies with the client, so pre-init it's also None.
    # execute_redis must surface this as RedisUnavailable (not RuntimeError)
    # so the M3 limiter's fail-open path catches it instead of leaking a 500.
    async def op(client):
        return "ok"

    with pytest.raises(RedisUnavailable):
        await execute_redis(op)


@pytest.mark.asyncio
async def test_execute_redis_uninitialized_raises_redis_not_initialized():
    async def op(client):
        return "ok"

    with pytest.raises(RedisNotInitialized):
        await execute_redis(op)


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


@pytest.mark.asyncio
async def test_execute_redis_returns_op_result():
    await init_redis()

    async def op(client):
        return "ok"

    assert await execute_redis(op) == "ok"


@pytest.mark.asyncio
async def test_execute_redis_opens_breaker_after_threshold_and_short_circuits():
    await init_redis()
    breaker = get_breaker()

    async def failing_op(client):
        raise RedisConnectionError("connection refused")

    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(RedisUnavailable):
            await execute_redis(failing_op)
    assert breaker.state == BreakerState.OPEN

    called = False

    async def any_op(client):
        nonlocal called
        called = True
        return "x"

    with pytest.raises(RedisUnavailable):
        await execute_redis(any_op)
    assert called is False


@pytest.mark.asyncio
async def test_execute_redis_command_error_propagates_without_tripping():
    await init_redis()

    async def bad_op(client):
        raise ValueError("simulated command error")

    with pytest.raises(ValueError):
        await execute_redis(bad_op)
    assert get_breaker().state == BreakerState.CLOSED


@pytest.mark.asyncio
async def test_execute_redis_trips_on_unreachable_redis(monkeypatch):
    # Real sockets: port 1 on localhost is closed, so connect fails instantly.
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    await init_redis()

    async def op(client):
        await client.ping()
        return True

    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(RedisUnavailable):
            await execute_redis(op)
    assert get_breaker().state == BreakerState.OPEN


@pytest.mark.asyncio
async def test_execute_redis_command_error_in_half_open_releases_probe():
    await init_redis()
    breaker = get_breaker()

    async def conn_error_op(client):
        raise RedisConnectionError("connection refused")

    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(RedisUnavailable):
            await execute_redis(conn_error_op)
    assert breaker.state == BreakerState.OPEN

    # Make the cooldown look elapsed so the next op half-opens the breaker.
    breaker._opened_at -= settings.BREAKER_COOLDOWN_SECONDS + 1

    async def command_error_op(client):
        raise ValueError("simulated WRONGTYPE command error")

    # A command error must propagate unchanged (not become RedisUnavailable)...
    with pytest.raises(ValueError):
        await execute_redis(command_error_op)

    # ...and must not wedge the breaker: a later op is admitted and closes it.
    async def ok_op(client):
        return "ok"

    assert await execute_redis(ok_op) == "ok"
    assert breaker.state == BreakerState.CLOSED

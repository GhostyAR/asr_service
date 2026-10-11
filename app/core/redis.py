"""Async Redis client lifecycle + breaker-guarded execution.

The pool is built lazily by ``init_redis()`` (called in the app lifespan)
and torn down explicitly by ``close_redis()`` — redis.asyncio has no
destructor magic, so skipping the explicit close leaks connections.
All runtime Redis access goes through ``execute_redis()`` so the circuit
breaker sees every operation.
"""
import logging
from typing import Awaitable, Callable, TypeVar

import redis.asyncio as redis

from app.core.breaker import CircuitBreaker
from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

_client: redis.Redis | None = None
_breaker: CircuitBreaker | None = None


class RedisUnavailable(Exception):
    """Raised when Redis is unreachable or the circuit breaker is open."""


class RedisNotInitialized(RedisUnavailable):
    """RedisUnavailable specifically because the client was never created.

    Distinguished so the rate limiter can keep failing open in processes
    that never ran the lifespan (tests, pre-lifespan window) instead of
    engaging the M4 in-process fallback.
    """


# redis-py's AuthenticationError subclasses ConnectionError, so a bad password
# also trips the breaker — acceptable here: a misconfigured Redis is unavailable.
_CONNECTION_ERRORS = (redis.ConnectionError, redis.TimeoutError)


async def init_redis() -> redis.Redis:
    """Create the shared client on an explicit pool (idempotent)."""
    global _client, _breaker
    if _client is None:
        timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
        pool = redis.ConnectionPool.from_url(
            settings.REDIS_URL,
            socket_timeout=timeout,
            socket_connect_timeout=timeout,
            decode_responses=True,
        )
        _client = redis.Redis(connection_pool=pool)
        _breaker = CircuitBreaker(
            failure_threshold=settings.BREAKER_FAILURE_THRESHOLD,
            cooldown_seconds=settings.BREAKER_COOLDOWN_SECONDS,
        )
    return _client


def get_redis() -> redis.Redis:
    """Return the initialized client; callers must not close it."""
    if _client is None:
        raise RuntimeError(
            "Redis client not initialized; call init_redis() in the app lifespan"
        )
    return _client


def get_breaker() -> CircuitBreaker:
    """Return the breaker bound to the current client (M3/M5 hook)."""
    if _breaker is None:
        raise RuntimeError("Redis client not initialized; call init_redis() first")
    return _breaker


async def close_redis() -> None:
    """Close the pool and reset to uninitialized (lifespan shutdown)."""
    global _client, _breaker
    if _client is not None:
        await _client.aclose()
        _client = None
    _breaker = None


async def execute_redis(op: Callable[[redis.Redis], Awaitable[T]]) -> T:
    """Run ``op(client)`` through the circuit breaker.

    Raises RedisUnavailable when the breaker is open (or a probe is already
    in flight), when the client has not been initialized (e.g. tests that skip
    init_redis), or when a connection-class error occurs. Command errors
    (e.g. WRONGTYPE) propagate unchanged and never trip the breaker.
    """
    if _client is None or _breaker is None:
        raise RedisNotInitialized("Redis client not initialized")
    breaker = get_breaker()
    if not breaker.allow():
        raise RedisUnavailable("Redis circuit breaker is open")
    client = get_redis()
    try:
        result = await op(client)
    except _CONNECTION_ERRORS as e:
        breaker.record_failure()
        raise RedisUnavailable(f"Redis connection failed: {e!r}") from e
    except BaseException:
        # Command errors, cancellation, and any other non-connection outcome
        # must not trip or close the breaker, but a half-open probe slot taken
        # by allow() must still be released so the breaker can't wedge open.
        breaker.record_command_error()
        raise
    breaker.record_success()
    return result

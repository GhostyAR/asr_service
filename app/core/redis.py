"""Async Redis client lifecycle, managed by the FastAPI lifespan.

The pool is built lazily by ``init_redis()`` (called in the app lifespan)
and torn down explicitly by ``close_redis()`` — redis.asyncio has no
destructor magic, so skipping the explicit close leaks connections.
"""
import logging

import redis.asyncio as redis

from app.core.config import settings

logger = logging.getLogger(__name__)

_client: redis.Redis | None = None


async def init_redis() -> redis.Redis:
    """Create the shared client on an explicit pool (idempotent)."""
    global _client
    if _client is None:
        timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
        pool = redis.ConnectionPool.from_url(
            settings.REDIS_URL,
            socket_timeout=timeout,
            socket_connect_timeout=timeout,
            decode_responses=True,
        )
        _client = redis.Redis(connection_pool=pool)
    return _client


def get_redis() -> redis.Redis:
    """Return the initialized client; callers must not close it."""
    if _client is None:
        raise RuntimeError(
            "Redis client not initialized; call init_redis() in the app lifespan"
        )
    return _client


async def close_redis() -> None:
    """Close the pool and reset to uninitialized (lifespan shutdown)."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None

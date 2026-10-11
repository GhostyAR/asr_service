"""Cache-aside helper for the auth dependency's user-by-id lookup (M5).

One key per user: ``user:{id}``, holding the ``UserRead`` JSON body with a
TTL of ``USER_CACHE_TTL_SECONDS``. Best-effort throughout: any Redis failure
degrades to a miss on reads and a silent skip on writes, so the caller falls
back to Postgres — connection-class failures arrive as RedisUnavailable
(RedisNotInitialized, "never initialized", subclasses it), while command
errors (e.g. WRONGTYPE) are re-raised unchanged by execute_redis and caught
here as RedisError. The helper can never make authentication fail; it can
only make it faster.

Accepted caveat: a concurrent auth lookup that read the DB before a
password-change commit can write the stale entry after that change's
invalidation, leaving it stale for at most one TTL. Accepted for a
single-node project; request/status data is deliberately not cached (spec §6).
"""
from typing import Optional

from redis.exceptions import RedisError

from app.core.config import settings
from app.core.redis import RedisUnavailable, execute_redis
from app.db.models.user import User
from app.schemas.user import UserRead

# Anything Redis can raise is caught below: RedisUnavailable (breaker open,
# connection-class failure, never initialized) or a command error the
# cache must ride through. Silent on purpose — spec §5 bans per-request
# logging, and with Redis down this fires on every authenticated request.
_REDIS_FAILURES = (RedisUnavailable, RedisError)


def user_cache_key(user_id: str) -> str:
    """Cache key for one user's UserRead JSON body."""
    return f"user:{user_id}"


async def get_cached_user(user_id: str) -> Optional[UserRead]:
    """Return the cached UserRead for ``user_id``, or None on miss/failure."""
    key = user_cache_key(user_id)

    async def op(client):
        return await client.get(key)

    try:
        raw = await execute_redis(op)
    except _REDIS_FAILURES:
        return None
    if raw is None:
        return None
    try:
        return UserRead.model_validate_json(raw)
    except ValueError:
        # Stale-format entry from before a deploy: degrade to a miss rather
        # than 500-ing every authenticated request until the TTL expires.
        return None


async def cache_user(user: User | UserRead) -> None:
    """Best-effort write of ``user`` into the cache with the configured TTL."""
    read_model = user if isinstance(user, UserRead) else UserRead.model_validate(user)
    key = user_cache_key(str(read_model.id))

    async def op(client):
        return await client.set(key, read_model.model_dump_json(), ex=settings.USER_CACHE_TTL_SECONDS)

    try:
        await execute_redis(op)
    except _REDIS_FAILURES:
        return  # degraded: skip the write; the next miss repopulates


async def invalidate_user(user_id: str) -> None:
    """Best-effort delete of one user's cache entry."""
    key = user_cache_key(user_id)

    async def op(client):
        return await client.delete(key)

    try:
        await execute_redis(op)
    except _REDIS_FAILURES:
        return

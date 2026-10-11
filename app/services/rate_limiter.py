"""Fixed-window rate limiter (Redis path + in-process fallback path).

One Redis key per (tier, identity, window): ``rl:{tier}:{identity}:{start}``,
incremented atomically by a small Lua script so INCR and the first-hit EXPIRE
cannot race (a naive INCR-then-EXPIRE can leave a permanent key if the
process dies between the two calls).

The window math is pure and clock-injected so it is unit-testable without
Redis; the Lua path is exercised by the integration tests in
tests/test_rate_limit.py. When Redis is unavailable this module raises
RedisUnavailable and the caller decides what to do (the dependency in
app/api/deps.py fails open until M4).
"""
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from app.core.config import settings
from app.core.redis import RedisUnavailable, execute_redis

_TIER_LIMIT_KEYS = {
    "auth": "RATE_LIMIT_AUTH_PER_MIN",
    "heavy": "RATE_LIMIT_HEAVY_PER_MIN",
    "read": "RATE_LIMIT_READ_PER_MIN",
}


def limit_for(tier: str) -> int:
    """Return the tier's per-window limit; ValueError for unknown tiers."""
    try:
        return getattr(settings, _TIER_LIMIT_KEYS[tier])
    except KeyError:
        raise ValueError(f"Unknown rate-limit tier: {tier!r}") from None


def window_start(now: float, window_seconds: int) -> int:
    """Start epoch of the fixed window containing ``now``."""
    return int(now) // window_seconds * window_seconds


def window_key(tier: str, identity: str, start: int) -> str:
    return f"rl:{tier}:{identity}:{start}"


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one counted request in its fixed window.

    ``degraded`` marks results produced by the in-process fallback limiter
    (Redis unavailable); ``headers()`` renders it as X-RateLimit-Degraded.
    """

    limit: int
    remaining: int
    reset_epoch: int  # epoch seconds of the window's end
    degraded: bool = False

    @classmethod
    def from_window(
        cls,
        limit: int,
        count: int,
        window_start: int,
        window_seconds: int,
        degraded: bool = False,
    ) -> "RateLimitResult":
        return cls(
            limit=limit,
            remaining=max(0, limit - count),
            reset_epoch=window_start + window_seconds,
            degraded=degraded,
        )

    def headers(self) -> dict[str, str]:
        headers = {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(self.reset_epoch),
        }
        if self.degraded:
            headers["X-RateLimit-Degraded"] = "true"
        return headers

    def retry_after(self, now: float) -> int:
        """Seconds until the window ends, rounded up, minimum 1."""
        return max(1, math.ceil(self.reset_epoch - now))


class RateLimitExceeded(Exception):
    """The identity's count in the current window exceeded the tier limit."""

    def __init__(self, result: RateLimitResult):
        self.result = result
        super().__init__("Rate limit exceeded")


# INCR + EXPIRE-on-first-hit in one atomic round-trip. ARGS: window seconds.
_LUA_INCREMENT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


async def check_rate_limit(
    tier: str,
    identity: str,
    clock: Callable[[], float] = time.time,
) -> RateLimitResult:
    """Count one request in the tier/identity's current fixed window.

    Raises RateLimitExceeded when the count exceeds the tier limit and
    RedisUnavailable when Redis is unreachable or the breaker is open.
    """
    limit = limit_for(tier)
    window = settings.RATE_LIMIT_WINDOW_SECONDS
    now = clock()
    start = window_start(now, window)
    key = window_key(tier, identity, start)

    async def op(client):
        return await client.eval(_LUA_INCREMENT, 1, key, window)

    count = await execute_redis(op)
    result = RateLimitResult.from_window(limit, count, start, window)
    if count > limit:
        raise RateLimitExceeded(result)
    return result


_FALLBACK_MAX_IDENTITIES = 10_000


class InProcessRateLimiter:
    """In-process fallback limiter used while Redis is unavailable (M4).

    Same fixed windows, same tier limits, same RateLimitResult semantics as
    the Redis path; every result is flagged degraded so responses carry
    X-RateLimit-Degraded: true.

    No lock, deliberately: the counter update below has no await point and
    runs only on the event-loop thread (all rate-limited endpoints and
    deps._enforce are async — sync endpoints would run on a threadpool and
    are the tripwire to revisit if ever introduced), so it cannot
    interleave.

    Accepted caveats (spec §5): counters are lost on restart and not shared
    if the app is ever scaled to multiple replicas; the structure is simply
    left unused once Redis recovers — stale windows self-rotate on the
    next use.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        max_identities: int = _FALLBACK_MAX_IDENTITIES,
    ):
        self._clock = clock
        self._max_identities = max_identities
        self._windows: OrderedDict[str, dict[str, tuple[int, int]]] = OrderedDict()

    def check(self, tier: str, identity: str) -> RateLimitResult:
        """Count one request for (tier, identity); raise when over limit."""
        limit = limit_for(tier)
        window = settings.RATE_LIMIT_WINDOW_SECONDS
        now = self._clock()
        start = window_start(now, window)

        tiers = self._windows.get(identity)
        if tiers is None:
            tiers = {}
            self._windows[identity] = tiers
        else:
            self._windows.move_to_end(identity)

        count_start, count = tiers.get(tier, (start, 0))
        if count_start != start:
            count_start, count = start, 0
        count += 1
        tiers[tier] = (count_start, count)

        while len(self._windows) > self._max_identities:
            self._windows.popitem(last=False)

        result = RateLimitResult.from_window(limit, count, start, window, degraded=True)
        if count > limit:
            raise RateLimitExceeded(result)
        return result


_FALLBACK = InProcessRateLimiter()


async def fallback_check_rate_limit(tier: str, identity: str) -> RateLimitResult:
    """Count one request in-process; the degraded-mode path of _enforce.

    Mirrors check_rate_limit()'s contract (same exceptions, same result
    shape) so callers treat both paths identically.
    """
    return _FALLBACK.check(tier, identity)

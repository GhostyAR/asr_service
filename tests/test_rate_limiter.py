"""Unit tests for the rate limiter's fixed-window math (no Redis)."""
import pytest

import app.services.rate_limiter as rate_limiter
from app.core.redis import RedisUnavailable
from app.services.rate_limiter import (
    InProcessRateLimiter,
    RateLimitExceeded,
    RateLimitResult,
    limit_for,
    window_key,
    window_start,
)


def test_window_start_rolls_over_on_boundary():
    assert window_start(0.0, 60) == 0
    assert window_start(59.9, 60) == 0
    assert window_start(60.0, 60) == 60
    assert window_start(119.9, 60) == 60
    assert window_start(120.0, 60) == 120


def test_window_key_format():
    assert window_key("auth", "1.2.3.4", 120) == "rl:auth:1.2.3.4:120"


def test_limit_for_reads_settings_and_rejects_unknown_tier():
    assert limit_for("auth") == 5
    assert limit_for("heavy") == 10
    assert limit_for("read") == 120
    with pytest.raises(ValueError):
        limit_for("nope")


def test_result_from_window_counts_remaining():
    result = RateLimitResult.from_window(limit=5, count=2, window_start=120, window_seconds=60)
    assert result.limit == 5
    assert result.remaining == 3
    assert result.reset_epoch == 180


def test_result_from_window_remaining_never_negative():
    result = RateLimitResult.from_window(limit=5, count=7, window_start=120, window_seconds=60)
    assert result.remaining == 0


def test_result_headers_are_string_values():
    result = RateLimitResult(limit=5, remaining=0, reset_epoch=180)
    assert result.headers() == {
        "X-RateLimit-Limit": "5",
        "X-RateLimit-Remaining": "0",
        "X-RateLimit-Reset": "180",
    }


def test_retry_after_rounds_up_and_clamps_to_one():
    result = RateLimitResult(limit=5, remaining=0, reset_epoch=180)
    assert result.retry_after(179.2) == 1  # ceil(0.8)
    assert result.retry_after(170.0) == 10
    assert result.retry_after(180.0) == 1  # clamped even after window end


def test_result_headers_include_degraded_only_when_flagged():
    plain = RateLimitResult(limit=5, remaining=0, reset_epoch=180)
    assert "X-RateLimit-Degraded" not in plain.headers()

    degraded = RateLimitResult(limit=5, remaining=0, reset_epoch=180, degraded=True)
    assert degraded.headers()["X-RateLimit-Degraded"] == "true"


class _FakeRedis:
    """Records eval() calls and returns a canned counter value."""

    def __init__(self, count: int):
        self.count = count
        self.calls = []

    async def eval(self, script, numkeys, key, ttl):
        self.calls.append((script, numkeys, key, ttl))
        return self.count


def _patch_execute(monkeypatch, fake_redis: _FakeRedis) -> None:
    async def fake_execute(op):
        return await op(fake_redis)

    monkeypatch.setattr(rate_limiter, "execute_redis", fake_execute)


@pytest.mark.asyncio
async def test_check_rate_limit_evaluates_script_and_returns_result(monkeypatch):
    fake = _FakeRedis(count=1)
    _patch_execute(monkeypatch, fake)

    result = await rate_limiter.check_rate_limit("auth", "1.2.3.4", clock=lambda: 125.0)

    assert result == RateLimitResult(limit=5, remaining=4, reset_epoch=180)
    script, numkeys, key, ttl = fake.calls[0]
    assert numkeys == 1
    assert key == "rl:auth:1.2.3.4:120"
    assert ttl == 60  # EXPIRE arg: the window length
    assert "INCR" in script and "EXPIRE" in script


@pytest.mark.asyncio
async def test_check_rate_limit_new_window_uses_new_key(monkeypatch):
    fake = _FakeRedis(count=1)
    _patch_execute(monkeypatch, fake)

    await rate_limiter.check_rate_limit("read", "u1", clock=lambda: 59.9)
    await rate_limiter.check_rate_limit("read", "u1", clock=lambda: 60.1)

    assert [key for (_, _, key, _) in fake.calls] == ["rl:read:u1:0", "rl:read:u1:60"]


@pytest.mark.asyncio
async def test_check_rate_limit_raises_exceeded_when_over_limit(monkeypatch):
    _patch_execute(monkeypatch, _FakeRedis(count=6))

    with pytest.raises(rate_limiter.RateLimitExceeded) as ei:
        await rate_limiter.check_rate_limit("auth", "1.2.3.4", clock=lambda: 125.0)

    assert ei.value.result.remaining == 0
    assert ei.value.result.limit == 5


@pytest.mark.asyncio
async def test_check_rate_limit_propagates_redis_unavailable(monkeypatch):
    async def fake_execute(op):
        raise RedisUnavailable("down")

    monkeypatch.setattr(rate_limiter, "execute_redis", fake_execute)

    with pytest.raises(RedisUnavailable):
        await rate_limiter.check_rate_limit("auth", "1.2.3.4")


class _CountingFakeRedis:
    """Fake that actually increments per key, for parity testing."""

    def __init__(self):
        self.counters = {}

    async def eval(self, script, numkeys, key, ttl):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]


def test_fallback_counts_and_trips():
    limiter = InProcessRateLimiter(clock=lambda: 125.0)

    first = limiter.check("auth", "1.2.3.4")
    assert first == RateLimitResult(limit=5, remaining=4, reset_epoch=180, degraded=True)

    for _ in range(4):
        limiter.check("auth", "1.2.3.4")

    with pytest.raises(RateLimitExceeded) as ei:
        limiter.check("auth", "1.2.3.4")
    assert ei.value.result.remaining == 0
    assert ei.value.result.limit == 5
    assert ei.value.result.degraded is True


def test_fallback_window_rollover_resets_count():
    clock = [59.9]
    limiter = InProcessRateLimiter(clock=lambda: clock[0])
    for _ in range(5):
        limiter.check("read", "u1")

    clock[0] = 60.1  # next 60s window begins
    result = limiter.check("read", "u1")

    assert result.remaining == 119  # count reset with the window


def test_fallback_identities_are_isolated():
    limiter = InProcessRateLimiter(clock=lambda: 125.0)

    first = limiter.check("auth", "1.1.1.1")
    second = limiter.check("auth", "2.2.2.2")

    assert first.remaining == 4
    assert second.remaining == 4  # a different identity starts fresh


def test_fallback_lru_evicts_least_recently_used():
    limiter = InProcessRateLimiter(clock=lambda: 125.0, max_identities=2)
    limiter.check("auth", "a")
    limiter.check("auth", "b")
    limiter.check("auth", "a")  # touching "a" makes "b" least-recent
    limiter.check("auth", "c")  # cap exceeded → "b" evicted wholesale

    kept = limiter.check("auth", "a")  # "a" was touched, still counted
    assert kept.remaining == 2  # 3rd request in its window

    fresh = limiter.check("auth", "b")  # evicted → fresh window again
    assert fresh.remaining == 4


@pytest.mark.asyncio
async def test_fallback_parity_with_redis_path(monkeypatch):
    """Same request sequence → same limit/remaining/reset on both paths."""
    fake = _CountingFakeRedis()

    async def fake_execute(op):
        return await op(fake)

    monkeypatch.setattr(rate_limiter, "execute_redis", fake_execute)
    clock = lambda: 125.0  # noqa: E731 — readability over a named def here
    limiter = InProcessRateLimiter(clock=clock)

    redis_results = [
        await rate_limiter.check_rate_limit("auth", "1.2.3.4", clock=clock)
        for _ in range(5)
    ]
    fallback_results = [limiter.check("auth", "1.2.3.4") for _ in range(5)]

    assert [(r.limit, r.remaining, r.reset_epoch) for r in redis_results] == [
        (r.limit, r.remaining, r.reset_epoch) for r in fallback_results
    ]

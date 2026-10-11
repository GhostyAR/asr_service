"""Unit tests for the rate limiter's fixed-window math (no Redis)."""
import pytest

import app.services.rate_limiter as rate_limiter
from app.core.redis import RedisUnavailable
from app.services.rate_limiter import (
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

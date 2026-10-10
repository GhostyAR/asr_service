"""Unit tests for the rate limiter's fixed-window math (no Redis)."""
import pytest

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
    assert window_key("auth", "1.2.3.4", 125.0, 60) == "rl:auth:1.2.3.4:120"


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

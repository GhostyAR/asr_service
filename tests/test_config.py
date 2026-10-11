"""Settings defaults for the Redis configuration fields (M1) and circuit breaker (M2)."""
from app.core.config import Settings


def test_redis_settings_defaults(monkeypatch):
    # Clear env vars and skip .env so defaults (not container config) are tested.
    for var in ("REDIS_URL", "REDIS_PASSWORD", "REDIS_OP_TIMEOUT_MS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.REDIS_URL == "redis://localhost:6379/0"
    assert s.REDIS_PASSWORD == ""
    assert s.REDIS_OP_TIMEOUT_MS == 50


def test_breaker_settings_defaults(monkeypatch):
    for var in ("BREAKER_FAILURE_THRESHOLD", "BREAKER_COOLDOWN_SECONDS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.BREAKER_FAILURE_THRESHOLD == 3
    assert s.BREAKER_COOLDOWN_SECONDS == 15.0


def test_rate_limit_settings_defaults(monkeypatch):
    for var in (
        "RATE_LIMIT_AUTH_PER_MIN",
        "RATE_LIMIT_HEAVY_PER_MIN",
        "RATE_LIMIT_READ_PER_MIN",
        "RATE_LIMIT_WINDOW_SECONDS",
    ):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.RATE_LIMIT_AUTH_PER_MIN == 5
    assert s.RATE_LIMIT_HEAVY_PER_MIN == 10
    assert s.RATE_LIMIT_READ_PER_MIN == 120
    assert s.RATE_LIMIT_WINDOW_SECONDS == 60

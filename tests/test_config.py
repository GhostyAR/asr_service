"""Settings defaults for the Redis configuration fields (M1)."""
from app.core.config import Settings


def test_redis_settings_defaults(monkeypatch):
    # Clear env vars and skip .env so defaults (not container config) are tested.
    for var in ("REDIS_URL", "REDIS_PASSWORD", "REDIS_OP_TIMEOUT_MS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.REDIS_URL == "redis://localhost:6379/0"
    assert s.REDIS_PASSWORD == ""
    assert s.REDIS_OP_TIMEOUT_MS == 50

"""Integration tests for the Redis rate limiter (M3).

Uses the real compose Redis: the autouse fixture initializes the shared
client and flushes counters before each test, then fully resets the module
state at teardown — other test files rely on the limiter failing open with
Redis uninitialized, so an initialized client must never leak.
"""
import time

import pytest
import pytest_asyncio

import app.core.redis as redis_module
from app.core.security import create_access_token


@pytest_asyncio.fixture(autouse=True)
async def live_redis():
    """Real Redis for this module only; no leakage into other test files."""
    redis_module._client = None
    redis_module._breaker = None
    await redis_module.init_redis()
    await redis_module.get_redis().flushdb()
    yield
    await redis_module.close_redis()


def auth_headers(user) -> dict:
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"
    }


@pytest.mark.asyncio
async def test_sixth_login_within_window_gets_429(client):
    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            data={"username": "nobody@example.com", "password": "wrong"},
        )
        assert resp.status_code == 400  # limiter passed the request through

    sixth = await client.post(
        "/api/v1/auth/login",
        data={"username": "nobody@example.com", "password": "wrong"},
    )

    assert sixth.status_code == 429
    assert sixth.json() == {"detail": "Rate limit exceeded"}
    assert sixth.headers["x-ratelimit-limit"] == "5"
    assert sixth.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(sixth.headers["retry-after"]) <= 60
    assert time.time() < int(sixth.headers["x-ratelimit-reset"]) <= time.time() + 61

"""Unit tests for the rate_limit dependency factory (fakes, no app/DB/Redis)."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app.api import deps
from app.core.redis import RedisNotInitialized, RedisUnavailable
from app.services.rate_limiter import RateLimitExceeded, RateLimitResult


def make_request(client=("203.0.113.9", 4444)) -> Request:
    """Build a Starlette Request with (or without) ASGI client info."""
    scope = {"type": "http", "headers": []}
    if client is not None:
        scope["client"] = client
    return Request(scope)


def make_result(limit=5, remaining=3) -> RateLimitResult:
    return RateLimitResult(limit=limit, remaining=remaining, reset_epoch=180)


@pytest.mark.asyncio
async def test_auth_tier_keys_on_client_ip_and_sets_headers(monkeypatch):
    seen = {}

    async def fake_check(tier, identity):
        seen["tier"] = tier
        seen["identity"] = identity
        return make_result()

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert seen == {"tier": "auth", "identity": "203.0.113.9"}
    assert returned == make_result()
    assert response.headers["x-ratelimit-limit"] == "5"
    assert response.headers["x-ratelimit-remaining"] == "3"


@pytest.mark.asyncio
async def test_missing_client_falls_back_to_unknown(monkeypatch):
    async def fake_check(tier, identity):
        assert identity == "unknown"
        return make_result()

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    await deps.rate_limit("auth")(request=make_request(client=None), response=Response())


@pytest.mark.asyncio
async def test_user_tier_keys_on_user_id(monkeypatch):
    seen = {}

    async def fake_check(tier, identity):
        seen["tier"] = tier
        seen["identity"] = identity
        return make_result(limit=120, remaining=119)

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    user = SimpleNamespace(id="abc-123")
    returned = await deps.rate_limit("read")(
        request=make_request(), response=Response(), current_user=user
    )

    assert seen == {"tier": "read", "identity": "abc-123"}
    assert returned.limit == 120


@pytest.mark.asyncio
async def test_over_limit_raises_429_with_headers(monkeypatch):
    async def fake_check(tier, identity):
        raise RateLimitExceeded(make_result(limit=5, remaining=0))

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    with pytest.raises(HTTPException) as ei:
        await deps.rate_limit("auth")(request=make_request(), response=Response())

    assert ei.value.status_code == 429
    assert ei.value.detail == "Rate limit exceeded"
    assert ei.value.headers["X-RateLimit-Limit"] == "5"
    assert ei.value.headers["X-RateLimit-Remaining"] == "0"
    assert int(ei.value.headers["Retry-After"]) >= 1


@pytest.mark.asyncio
async def test_redis_unavailable_falls_back_and_flags_degraded(monkeypatch):
    async def fake_check(tier, identity):
        raise RedisUnavailable("breaker open")

    async def fake_fallback(tier, identity):
        return RateLimitResult(limit=5, remaining=3, reset_epoch=180, degraded=True)

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    monkeypatch.setattr(deps, "fallback_check_rate_limit", fake_fallback)
    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert returned is not None
    assert returned.degraded is True
    assert response.headers["x-ratelimit-degraded"] == "true"
    assert response.headers["x-ratelimit-limit"] == "5"


@pytest.mark.asyncio
async def test_fallback_over_limit_raises_429_with_degraded_headers(monkeypatch):
    """A degraded 429 keeps Retry-After AND the X-RateLimit-Degraded flag."""

    async def fake_check(tier, identity):
        raise RedisUnavailable("down")

    async def fake_fallback(tier, identity):
        raise RateLimitExceeded(
            RateLimitResult(limit=5, remaining=0, reset_epoch=180, degraded=True)
        )

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    monkeypatch.setattr(deps, "fallback_check_rate_limit", fake_fallback)
    with pytest.raises(HTTPException) as ei:
        await deps.rate_limit("auth")(request=make_request(), response=Response())

    assert ei.value.status_code == 429
    assert ei.value.headers["X-RateLimit-Degraded"] == "true"
    assert int(ei.value.headers["Retry-After"]) >= 1


@pytest.mark.asyncio
async def test_redis_not_initialized_still_fails_open(monkeypatch):
    """Uninitialized Redis keeps the old fail-open: None, no headers."""

    async def fake_check(tier, identity):
        raise RedisNotInitialized("not initialized")

    async def boom_fallback(tier, identity):  # pragma: no cover - must not run
        raise AssertionError("fallback must not run when Redis was never initialized")

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    monkeypatch.setattr(deps, "fallback_check_rate_limit", boom_fallback)
    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert returned is None
    assert "x-ratelimit-limit" not in response.headers


def test_unknown_tier_fails_at_factory():
    with pytest.raises(ValueError):
        deps.rate_limit("nope")

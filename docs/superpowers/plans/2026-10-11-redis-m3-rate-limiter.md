# Redis M3 — Rate Limiter (Redis Path) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Enforce tiered fixed-window rate limits (Lua INCR+EXPIRE in Redis) on every `/api/v1` route via a `rate_limit(tier)` dependency, with `X-RateLimit-*` headers on successes, 429 + `Retry-After` on over-limit, and fail-open behavior when Redis is unavailable (the in-process fallback limiter is M4).

**Architecture:** `app/services/rate_limiter.py` holds the fixed-window math as pure, clock-injected functions plus `check_rate_limit()`, which increments `rl:{tier}:{identity}:{window_start}` in Redis through M2's `execute_redis()` (so the breaker sees every op). `app/api/deps.py` gains a `rate_limit(tier)` dependency factory: auth-tier routes key on client IP and run pre-auth; all other tiers key on the authenticated user via the already-cached `get_current_user`. Routes stay thin — normal routes get the dependency in `dependencies=[...]` (headers set on the injected `Response`); the four raw-`Response` routes take the `RateLimitResult` as a parameter and merge its headers explicitly (FastAPI drops dependency-set headers when a route returns a raw `Response`).

**Tech Stack:** redis-py 8.x `EVAL` (Lua), FastAPI dependencies, stdlib only otherwise. No new packages.

**Spec:** `docs/superpowers/specs/2026-10-10-redis-rate-limit-cache-design.md` (§4 rate limiting, §5 breaker integration, §7 config)
**Branch:** merge M2 (`feat/redis-breaker`) to `dev` first, then `git checkout -b feat/redis-limiter dev`; if M2 is not merged yet, continue on `feat/redis-breaker`.

## Global Constraints

- Tests run **only inside Docker**: `docker compose exec app pytest`. Never run pytest locally.
- **After any test run that touched the DB (integration tests) or any full-suite run, restart the container**: `docker compose restart app`. The suite drops all DB tables.
- No `print()` — use `logging.getLogger(__name__)`, matching existing modules. Python 3.12; async-only Redis/DB access.
- **Decided behaviors (grilling session 2026-10-11):**
  - **Fail open** when `execute_redis()` raises `RedisUnavailable` (breaker open, connection failure, or client uninitialized): allow the request, return no rate-limit headers. M4 replaces this with the in-process fallback limiter.
  - **Command errors propagate**: only `RedisUnavailable` is caught by the limiter path; unexpected Redis errors surface as loud 500s.
  - **Every `/api/v1` route is limited** (user decision): `auth` tier (IP-keyed, 5/min): `POST /auth/register`, `POST /auth/login`; `heavy` tier (user-keyed, 10/min): `POST /uploads/upload`, `POST /requests/`, `POST /requests/{id}/retry`; `read` tier (user-keyed, 120/min): `GET /uploads/files`, `GET /uploads/files/{id}/download`, `GET /auth/me`, `GET /requests/`, `GET /requests/statuses`, `GET /requests/{id}`, `GET /requests/{id}/download`. Template/static/`/health` routes are not limited.
  - **Raw-`Response` routes merge headers explicitly** (user decision): `/requests/statuses`, `/uploads/files/{id}/download`, `/requests/{id}/download` take `Optional[RateLimitResult]` and merge its headers into the `Response` they build.
  - `Retry-After` = seconds to window end, **rounded up** (`max(1, ceil(reset_epoch - now))`). `X-RateLimit-Reset` = epoch seconds of window end.
  - The `rate_limit(tier)` dependency runs **before** route bodies (decorator `dependencies=[...]`, or first in the signature for raw routes) so over-limit requests are rejected before any DB work in the route.
  - Lua script runs via plain `EVAL` each call — no `EVALSHA`/`register_script` (script is ~100 bytes; one round-trip either way).
  - Tier names are the literal strings `"auth" | "heavy" | "read"`; unknown tiers raise `ValueError` at dependency-creation time (import), not per request.
  - Swagger: every limited route gets `responses={429: {"description": "Rate limit exceeded"}}`.
- Spec values (verbatim, §4.2/§4.3/§7): key `rl:{tier}:{identity}:{window_start_epoch}`; 60-second windows; `X-Forwarded-For` is **not** trusted (no reverse proxy exists); config keys `RATE_LIMIT_AUTH_PER_MIN=5`, `RATE_LIMIT_HEAVY_PER_MIN=10`, `RATE_LIMIT_READ_PER_MIN=120`, `RATE_LIMIT_WINDOW_SECONDS=60`.
- **M2 interfaces consumed** (from `app/core/redis.py`, do not rename): `await init_redis() -> redis.asyncio.Redis`, `get_redis() -> redis.asyncio.Redis`, `await close_redis() -> None`, `class RedisUnavailable(Exception)`, `await execute_redis(op)` where `op: async def op(client) -> T`. Test fixture state: module globals `_client`, `_breaker`.
- **Known limitation (accepted):** responses raised as `HTTPException` by route bodies or auth (401/404/400) do not carry `X-RateLimit-*` headers — only success responses and 429s do. The request is still counted. Fixing this would need an exception-handler middleware, which the spec excludes (no middleware).
- **Test-suite isolation (critical):** the existing suite never runs the lifespan, so `init_redis()` is never called there and the limiter fails open — existing tests must stay untouched. The new integration test file initializes real Redis in an autouse fixture and **must fully reset the module globals at teardown** (`close_redis()`), or a leaked initialized client + live Redis would 429 the existing auth tests (they share one test IP and would exceed 5 logins/min).

---

### Task 1: Rate-limit settings + `.env.example`

**Files:**
- Modify: `app/core/config.py` (add 4 fields to `Settings`, after the breaker block)
- Modify: `.env.example` (append 4 lines)
- Test: `tests/test_config.py` (extend; created in M1)

**Interfaces:**
- Consumes: existing `Settings` class
- Produces: `settings.RATE_LIMIT_AUTH_PER_MIN: int` (5), `settings.RATE_LIMIT_HEAVY_PER_MIN: int` (10), `settings.RATE_LIMIT_READ_PER_MIN: int` (120), `settings.RATE_LIMIT_WINDOW_SECONDS: int` (60) — Task 3 reads all four.

- [x] **Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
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
```

- [x] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: FAIL — `AttributeError` on the missing `RATE_LIMIT_AUTH_PER_MIN` attribute.

- [x] **Step 3: Add the fields**

In `app/core/config.py`, inside `Settings` after the breaker block:

```python
    # Rate limiting (M3) — fixed-window tiers; defaults per spec §4.4
    RATE_LIMIT_AUTH_PER_MIN: int = Field(5, env="RATE_LIMIT_AUTH_PER_MIN")
    RATE_LIMIT_HEAVY_PER_MIN: int = Field(10, env="RATE_LIMIT_HEAVY_PER_MIN")
    RATE_LIMIT_READ_PER_MIN: int = Field(120, env="RATE_LIMIT_READ_PER_MIN")
    RATE_LIMIT_WINDOW_SECONDS: int = Field(60, env="RATE_LIMIT_WINDOW_SECONDS")
```

- [x] **Step 4: Update `.env.example`**

Append:

```
# Rate limiting (M3): fixed window per tier; values per design spec §4.4
RATE_LIMIT_AUTH_PER_MIN=5
RATE_LIMIT_HEAVY_PER_MIN=10
RATE_LIMIT_READ_PER_MIN=120
RATE_LIMIT_WINDOW_SECONDS=60
```

- [x] **Step 5: Run test to verify it passes**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: PASS (both M1/M2 and the new test).

- [x] **Step 6: Commit**

```bash
git add app/core/config.py .env.example tests/test_config.py
git commit -m "feat(config): rate-limit tier and window settings"
```

---

### Task 2: `execute_redis()` raises `RedisUnavailable` when uninitialized

The existing suite never runs the lifespan, so `init_redis()` is never called there; today `execute_redis()` leaks a `RuntimeError` from `get_breaker()`/`get_redis()` in that state. Uninitialized **is** unavailable — normalize it so the limiter's single `except RedisUnavailable` covers every unavailability flavor.

**Files:**
- Modify: `app/core/redis.py` (`execute_redis`, lines ~78–101)
- Test: `tests/test_redis_client.py` (extend)

**Interfaces:**
- Consumes: M2's `get_breaker()` / `get_redis()` (unchanged — they still raise `RuntimeError` directly)
- Produces: tightened contract — `execute_redis()` raises `RedisUnavailable` (never `RuntimeError`) whenever Redis is unusable for any reason. Task 4's `check_rate_limit()` and Task 5's `_enforce()` rely on exactly this.

- [x] **Step 1: Write the failing test**

Append to `tests/test_redis_client.py` (its autouse fixture already resets `_client`/`_breaker`; imports `execute_redis`, `RedisUnavailable`, `pytest` exist):

```python
@pytest.mark.asyncio
async def test_execute_redis_uninitialized_raises_redis_unavailable():
    async def op(client):
        return "ok"

    with pytest.raises(RedisUnavailable):
        await execute_redis(op)
```

- [x] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_redis_client.py -v
```

Expected: FAIL — `RuntimeError: Redis client not initialized...` escapes instead of `RedisUnavailable`.

- [x] **Step 3: Update `execute_redis`**

In `app/core/redis.py`, replace the first two lines of `execute_redis`'s body:

```python
    breaker = get_breaker()
    client = get_redis()
```

with:

```python
    try:
        breaker = get_breaker()
        client = get_redis()
    except RuntimeError as e:
        # Uninitialized (tests without the lifespan, or early shutdown) is
        # just another flavor of "Redis unavailable" for callers.
        raise RedisUnavailable("Redis client not initialized") from e
```

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_redis_client.py tests/test_breaker.py -v
```

Expected: PASS — all 8 redis-client tests (4 M1 + 4 M2 + the new one = 9 total in the file) and 7 breaker tests.

- [x] **Step 5: Commit**

```bash
git add app/core/redis.py tests/test_redis_client.py
git commit -m "feat(core): execute_redis raises RedisUnavailable when uninitialized"
```

---

### Task 3: `rate_limiter.py` — pure fixed-window math + `RateLimitResult`

**Files:**
- Create: `app/services/rate_limiter.py`
- Test: `tests/test_rate_limiter.py` (new file)

**Interfaces:**
- Consumes: nothing Redis-related yet (pure module; `settings` read in `limit_for`)
- Produces (Tasks 4, 5 and the integration tests rely on these exact names):
  - `limit_for(tier: str) -> int` — raises `ValueError` for unknown tiers
  - `window_start(now: float, window_seconds: int) -> int`
  - `window_key(tier: str, identity: str, now: float, window_seconds: int) -> str` — format `rl:{tier}:{identity}:{window_start}`
  - `@dataclass(frozen=True) RateLimitResult` with fields `limit: int`, `remaining: int`, `reset_epoch: int`; classmethod `from_window(limit, count, window_start, window_seconds) -> RateLimitResult`; methods `headers() -> dict[str, str]` (the three `X-RateLimit-*` headers, string values) and `retry_after(now: float) -> int` (`max(1, ceil(reset_epoch - now))`)
  - `class RateLimitExceeded(Exception)` with `.result: RateLimitResult`

- [x] **Step 1: Write the failing tests**

Create `tests/test_rate_limiter.py`:

```python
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
```

- [x] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: FAIL/ERROR — `ModuleNotFoundError: No module named 'app.services.rate_limiter'`.

- [x] **Step 3: Write the module**

Create `app/services/rate_limiter.py`:

```python
"""Fixed-window rate limiter (Redis path; in-process fallback arrives in M4).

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
from dataclasses import dataclass
from typing import Callable

from app.core.config import settings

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


def window_key(tier: str, identity: str, now: float, window_seconds: int) -> str:
    return f"rl:{tier}:{identity}:{window_start(now, window_seconds)}"


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one counted request in its fixed window."""

    limit: int
    remaining: int
    reset_epoch: int  # epoch seconds of the window's end

    @classmethod
    def from_window(
        cls, limit: int, count: int, window_start: int, window_seconds: int
    ) -> "RateLimitResult":
        return cls(
            limit=limit,
            remaining=max(0, limit - count),
            reset_epoch=window_start + window_seconds,
        )

    def headers(self) -> dict[str, str]:
        return {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(self.remaining),
            "X-RateLimit-Reset": str(self.reset_epoch),
        }

    def retry_after(self, now: float) -> int:
        """Seconds until the window ends, rounded up, minimum 1."""
        return max(1, math.ceil(self.reset_epoch - now))


class RateLimitExceeded(Exception):
    """The identity's count in the current window exceeded the tier limit."""

    def __init__(self, result: RateLimitResult):
        self.result = result
        super().__init__("Rate limit exceeded")
```

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: PASS (7 tests).

- [x] **Step 5: Commit**

```bash
git add app/services/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat(services): fixed-window rate-limit math (pure, clock-injected)"
```

---

### Task 4: `check_rate_limit()` — Lua fixed-window counter through `execute_redis()`

**Files:**
- Modify: `app/services/rate_limiter.py` (append)
- Test: `tests/test_rate_limiter.py` (extend)

**Interfaces:**
- Consumes: Task 3's `limit_for` / `window_start` / `window_key` / `RateLimitResult` / `RateLimitExceeded`; M2's `execute_redis` + `RedisUnavailable` (imported into the module namespace so tests can monkeypatch `rate_limiter.execute_redis`)
- Produces (Task 5 depends on this exact signature):
  - `await check_rate_limit(tier: str, identity: str, clock: Callable[[], float] = time.time) -> RateLimitResult` — raises `RateLimitExceeded(result)` when over limit, propagates `RedisUnavailable` on unavailability

- [x] **Step 1: Write the failing tests**

Append to `tests/test_rate_limiter.py` (new imports at the top of the file):

```python
import app.services.rate_limiter as rate_limiter
from app.core.redis import RedisUnavailable
```

Append the tests:

```python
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
```

- [x] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: FAIL/ERROR — `AttributeError: ... has no attribute 'check_rate_limit'`.

- [x] **Step 3: Implement `check_rate_limit`**

Append to `app/services/rate_limiter.py` (update the module import line to also bring in `execute_redis`):

```python
from app.core.redis import RedisUnavailable, execute_redis
```

Then append at the end of the module:

```python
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
    key = window_key(tier, identity, now, window)

    async def op(client):
        return await client.eval(_LUA_INCREMENT, 1, key, window)

    count = await execute_redis(op)
    result = RateLimitResult.from_window(limit, count, start, window)
    if count > limit:
        raise RateLimitExceeded(result)
    return result
```

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: PASS (11 tests).

- [x] **Step 5: Commit**

```bash
git add app/services/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat(services): check_rate_limit() Lua fixed-window counter"
```

---

### Task 5: `rate_limit(tier)` dependency factory in `app/api/deps.py`

**Files:**
- Modify: `app/api/deps.py`
- Test: `tests/test_rate_limit_deps.py` (new file)

**Interfaces:**
- Consumes: Task 4's `check_rate_limit(tier, identity)`; Task 3's `RateLimitResult` / `RateLimitExceeded` / `limit_for`; M2's `RedisUnavailable`; existing `get_current_user` (shared/cached with the route's own dependency — no second DB lookup)
- Produces (Tasks 6–8 wire this into routes):
  - `rate_limit(tier: str)` → an async FastAPI dependency. For `"auth"`: signature `(request: Request, response: Response)`. For every other tier: `(request, response, current_user: UserRead = Depends(get_current_user))`. Returns `Optional[RateLimitResult]` — the counted result (or `None` when Redis was unavailable). Raises `HTTPException(429, detail="Rate limit exceeded", headers={X-RateLimit-*, Retry-After})` when over limit; sets the three `X-RateLimit-*` headers on the injected `response` otherwise.
  - `_client_identity(request: Request) -> str` — `request.client.host`, or `"unknown"` when the ASGI scope has no client

- [x] **Step 1: Write the failing tests**

Create `tests/test_rate_limit_deps.py`:

```python
"""Unit tests for the rate_limit dependency factory (fakes, no app/DB/Redis)."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from app.api import deps
from app.core.redis import RedisUnavailable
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
async def test_redis_unavailable_fails_open_without_headers(monkeypatch):
    async def fake_check(tier, identity):
        raise RedisUnavailable("breaker open")

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert returned is None
    assert "x-ratelimit-limit" not in response.headers


def test_unknown_tier_fails_at_factory():
    with pytest.raises(ValueError):
        deps.rate_limit("nope")
```

- [x] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limit_deps.py -v
```

Expected: FAIL/ERROR — `AttributeError: module 'app.api.deps' has no attribute 'rate_limit'`.

- [x] **Step 3: Implement the factory**

In `app/api/deps.py`:

Update the imports at the top:

```python
import time
from typing import Optional

from fastapi import Depends, HTTPException, Request, Response, status
```

(`Request` is already imported there; add `Response` to the same line. Keep the existing `Optional` import if present — the file already has `from typing import Optional`.)

Add below the existing imports:

```python
from app.core.redis import RedisUnavailable
from app.services.rate_limiter import (
    RateLimitExceeded,
    RateLimitResult,
    check_rate_limit,
    limit_for,
)
```

Append at the end of the file:

```python
def _client_identity(request: Request) -> str:
    """Rate-limit identity for pre-auth routes.

    There is no reverse proxy (standing decision), so X-Forwarded-For is
    never trusted — the immediate peer is the client.
    """
    return request.client.host if request.client else "unknown"


async def _enforce(
    tier: str, identity: str, response: Response
) -> Optional[RateLimitResult]:
    """Run the limiter for one request; map outcomes to HTTP behavior."""
    try:
        rl_result = await check_rate_limit(tier, identity)
    except RedisUnavailable:
        # Fail open until M4's in-process fallback: Redis being down must
        # not take the API down with it.
        return None
    except RateLimitExceeded as exceeded:
        headers = {
            **exceeded.result.headers(),
            "Retry-After": str(exceeded.result.retry_after(time.time())),
        }
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers=headers,
        )
    for name, value in rl_result.headers().items():
        response.headers[name] = value
    return rl_result


def rate_limit(tier: str):
    """Build a per-route rate-limit dependency for ``tier``.

    auth-tier routes key on client IP and run pre-auth (no token exists
    yet); every other tier keys on the authenticated user via
    get_current_user, which FastAPI caches per request — the route's own
    dependency reuses it without a second DB lookup. Returns the
    RateLimitResult so routes that build raw Response objects can merge the
    headers; None means Redis was unavailable and the request passed.
    """
    limit_for(tier)  # typo'd tiers fail at import time, not per request

    if tier == "auth":

        async def dependency(
            request: Request, response: Response
        ) -> Optional[RateLimitResult]:
            return await _enforce(tier, _client_identity(request), response)

    else:

        async def dependency(
            request: Request,
            response: Response,
            current_user: UserRead = Depends(get_current_user),
        ) -> Optional[RateLimitResult]:
            return await _enforce(tier, str(current_user.id), response)

    return dependency
```

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limit_deps.py -v
```

Expected: PASS (6 tests).

- [x] **Step 5: Commit**

```bash
git add app/api/deps.py tests/test_rate_limit_deps.py
git commit -m "feat(api): rate_limit(tier) dependency factory with fail-open degraded mode"
```

---

### Task 6: Wire the `auth` tier + first integration test file

**Files:**
- Modify: `app/api/v1/endpoints/auth.py` (decorate `register` and `login`)
- Test: `tests/test_rate_limit.py` (new file — integration; extended in Tasks 7–8)

**Interfaces:**
- Consumes: `rate_limit` from `app.api.deps` (Task 5)
- Produces: `POST /api/v1/auth/register` and `POST /api/v1/auth/login` limited at 5/min per client IP, 429 + headers + `Retry-After` on the 6th. The `live_redis` fixture and `auth_headers()` helper in `tests/test_rate_limit.py` are reused by Tasks 7–8.

- [x] **Step 1: Write the failing integration test**

Create `tests/test_rate_limit.py`:

```python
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
```

- [x] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: FAIL — the 6th login returns 400, not 429 (no limiter wired yet).

- [x] **Step 3: Wire `register` and `login`**

In `app/api/v1/endpoints/auth.py`:

Update the deps import line:

```python
from app.api.deps import get_current_user, rate_limit
```

Decorate the two routes (add the two keyword arguments to each decorator, leaving everything else untouched):

```python
@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("auth"))],
)
```

```python
@router.post(
    "/login",
    response_model=Token,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("auth"))],
)
```

- [x] **Step 4: Run test to verify it passes**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: PASS (1 test).

- [x] **Step 5: Run the existing auth tests to confirm no interference**

```bash
docker compose exec app pytest tests/test_auth_login.py tests/test_auth_register.py tests/test_protected_route.py -v
```

Expected: PASS — these files never initialize Redis, so the limiter fails open and their logins are unlimited. (This is the fail-open decision paying off.)

- [x] **Step 6: Restart the container (integration tests touched the DB)**

```bash
docker compose restart app
```

- [x] **Step 7: Commit**

```bash
git add app/api/v1/endpoints/auth.py tests/test_rate_limit.py
git commit -m "feat(api): auth-tier rate limit on login/register (5/min per IP)"
```

---

### Task 7: Wire the `heavy` and `read` tiers on JSON-model routes

**Files:**
- Modify: `app/api/v1/endpoints/auth.py` (decorate `read_current_user` — `/auth/me`)
- Modify: `app/api/v1/endpoints/uploads.py` (decorate `upload_file`, `list_user_files`)
- Modify: `app/api/v1/endpoints/requests.py` (decorate `submit_transcription_request_endpoint`, `list_transcription_requests`, `get_transcription_request`, `retry_transcription_request`)
- Test: `tests/test_rate_limit.py` (extend)

**Interfaces:**
- Consumes: `rate_limit` from `app.api.deps` (Task 5)
- Produces: heavy tier (10/min per user) on upload/submit/retry; read tier (120/min per user) on `/auth/me`, files list, requests list/get. Swagger shows 429 on all of them.

- [x] **Step 1: Write the failing integration tests**

Append to `tests/test_rate_limit.py` (add these imports at the top of the file):

```python
import io

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate
```

Append the tests:

```python
@pytest.mark.asyncio
async def test_read_tier_headers_on_auth_me(client, test_user):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert resp.headers["x-ratelimit-remaining"] == "119"
    assert time.time() < int(resp.headers["x-ratelimit-reset"]) <= time.time() + 61


@pytest.mark.asyncio
async def test_read_tier_headers_on_requests_list(client, test_user):
    resp = await client.get("/api/v1/requests/", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_read_tier_headers_on_request_get(client, db, test_user, test_audio_file):
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    resp = await client.get(
        f"/api/v1/requests/{req.id}", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_heavy_tier_headers_on_upload(client, test_user, fake_object_store):
    file = io.BytesIO(
        b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    )
    resp = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", file, "audio/mpeg")},
    )
    assert resp.status_code == 201
    assert resp.headers["x-ratelimit-limit"] == "10"
    assert resp.headers["x-ratelimit-remaining"] == "9"


@pytest.mark.asyncio
async def test_openapi_documents_429_on_limited_routes(client):
    schema = (await client.get("/openapi.json")).json()
    login_op = schema["paths"]["/api/v1/auth/login"]["post"]
    assert "429" in login_op["responses"]
    me_op = schema["paths"]["/api/v1/auth/me"]["get"]
    assert "429" in me_op["responses"]
```

- [x] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: FAIL — 429-header assertions fail (`KeyError`/missing header) on the unwired routes; the 6th-login test from Task 6 still passes.

- [x] **Step 3: Wire the routes**

`app/api/v1/endpoints/auth.py` — decorate `/me`:

```python
@router.get(
    "/me",
    response_model=UserRead,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
```

`app/api/v1/endpoints/uploads.py` — update the deps import line and decorate the two routes:

```python
from app.api.deps import get_current_user, rate_limit
```

```python
@router.post(
    "/upload",
    response_model=AudioFileRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("heavy"))],
)
```

```python
@router.get(
    "/files",
    response_model=PaginatedAudioFiles,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
```

`app/api/v1/endpoints/requests.py` — update the deps import line and decorate the four routes:

```python
from app.api.deps import get_async_db, get_current_user, rate_limit
```

```python
@router.post(
    "/",
    response_model=TranscriptionRequestRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("heavy"))],
)
```

```python
@router.get(
    "/",
    response_model=PaginatedTranscriptionRequests,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
```

```python
@router.get(
    "/{request_id}",
    response_model=TranscriptionRequestRead,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
```

```python
@router.post(
    "/{request_id}/retry",
    response_model=TranscriptionRequestRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("heavy"))],
)
```

Leave `GET /statuses` and `GET /{request_id}/download` untouched — Task 8 handles them (they are raw-`Response` routes).

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: PASS (6 tests).

- [x] **Step 5: Run the neighboring suites to confirm no interference**

```bash
docker compose exec app pytest tests/test_uploads.py tests/test_request_submit.py tests/test_request_statuses_endpoint.py tests/test_audio_endpoint.py tests/test_request_download.py -v
```

Expected: PASS — these files never initialize Redis, so the limiter fails open everywhere.

- [x] **Step 6: Restart the container (integration tests touched the DB)**

```bash
docker compose restart app
```

- [x] **Step 7: Commit**

```bash
git add app/api/v1/endpoints/auth.py app/api/v1/endpoints/uploads.py app/api/v1/endpoints/requests.py tests/test_rate_limit.py
git commit -m "feat(api): heavy/read tier limits with X-RateLimit headers on /api/v1 routes"
```

---

### Task 8: Raw-`Response` routes merge rate-limit headers explicitly

FastAPI drops dependency-set headers when a route returns a raw `Response` object — which `/requests/statuses` (304 `Response` + `JSONResponse`) and both download endpoints do. These routes take the `RateLimitResult` as a parameter and merge its headers themselves.

**Files:**
- Modify: `app/api/v1/endpoints/requests.py` (`list_transcription_request_statuses`, `download_transcription`)
- Modify: `app/api/v1/endpoints/uploads.py` (`download_file`)
- Test: `tests/test_rate_limit.py` (extend)

**Interfaces:**
- Consumes: `rate_limit` dependency returning `Optional[RateLimitResult]` (Task 5); `RateLimitResult.headers()` returning a `dict[str, str]`
- Produces: all three raw routes carry `X-RateLimit-*` on success (including the 304), and 429s there come from the same dependency. **Do not move the `/statuses` route declaration** — it must stay above `/{request_id}` (see the NOTE comment in the file).

- [x] **Step 1: Write the failing integration tests**

Append to `tests/test_rate_limit.py`:

```python
@pytest.mark.asyncio
async def test_statuses_headers_on_200_and_304(client, test_user):
    headers = auth_headers(test_user)
    first = await client.get("/api/v1/requests/statuses", headers=headers)
    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "120"

    etag = first.headers["etag"]
    second = await client.get(
        "/api/v1/requests/statuses", headers={**headers, "If-None-Match": etag}
    )
    assert second.status_code == 304
    assert second.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_audio_download_headers(client, test_user, test_audio_file, fake_object_store):
    fake_object_store.objects[test_audio_file.blob.file_path] = b"fake audio"
    resp = await client.get(
        f"/api/v1/uploads/files/{test_audio_file.id}/download",
        headers=auth_headers(test_user),
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert "attachment" in resp.headers["content-disposition"]


@pytest.mark.asyncio
async def test_transcription_download_headers(client, db, test_user, test_audio_file):
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_result(req.id, "Hello world transcription", str(test_user.id))

    resp = await client.get(
        f"/api/v1/requests/{req.id}/download", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert "attachment" in resp.headers["content-disposition"]
```

- [x] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: FAIL — the three raw routes return no `x-ratelimit-*` headers (KeyError on the assert).

- [x] **Step 3: Update the three routes**

`app/api/v1/endpoints/requests.py` — update imports at the top (add `rate_limit` to the deps import if not already there from Task 7, and add the new import):

```python
from app.api.deps import get_async_db, get_current_user, rate_limit
from app.services.rate_limiter import RateLimitResult
```

Rewrite `list_transcription_request_statuses` — add the `rl` parameter as the **first** parameter and merge headers into both response paths (keep the route declaration order and the NOTE comment untouched):

```python
@router.get("/statuses", response_model=List[TranscriptionRequestStatusRead],
            responses={429: {"description": "Rate limit exceeded"}})
async def list_transcription_request_statuses(
    request: Request,
    rl: Optional[RateLimitResult] = Depends(rate_limit("read")),
    search: Optional[str] = Query(None, description="Search by stored filename"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Return id and status only for the rows the current filtered view shows.

    Designed for the dashboard's 3-second poll: the client sends the ETag from
    its previous response as ``If-None-Match`` and receives an empty ``304`` when
    nothing visible has changed, so the full ``GET /requests/`` payload is only
    fetched when a row's status or the visible row set actually changed.
    """
    valid_statuses = {"pending", "processing", "completed", "failed"}
    if status and status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}"
        )
    repo = TranscriptionRequestRepository(db)
    pairs = await repo.get_statuses_by_user(
        str(current_user.id),
        search=search,
        status=status,
        page=page,
        size=size,
    )
    etag = _compute_etag(pairs)
    response_headers = {"ETag": etag, "Cache-Control": "no-store"}
    if rl is not None:
        response_headers.update(rl.headers())
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=response_headers)
    payload = [
        {"id": request_id, "status": request_status}
        for request_id, request_status in pairs
    ]
    return JSONResponse(content=payload, headers=response_headers)
```

Rewrite `download_transcription` the same way:

```python
@router.get("/{request_id}/download",
            responses={429: {"description": "Rate limit exceeded"}})
async def download_transcription(
    request_id: str,
    rl: Optional[RateLimitResult] = Depends(rate_limit("read")),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Download the transcription result as a plain-text file.
    Only available for completed requests that have result_text.
    """
    repo = TranscriptionRequestRepository(db)
    request = await repo.get_by_id_and_user(request_id, str(current_user.id))
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found or access denied"
        )
    if request.status != "completed" or not request.result_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No transcription result available for download"
        )
    filename = f"transcription-{str(request_id)[:8]}.txt"
    response_headers = {"Content-Disposition": f"attachment; filename={filename}"}
    if rl is not None:
        response_headers.update(rl.headers())
    return Response(
        content=request.result_text,
        media_type="text/plain",
        headers=response_headers
    )
```

`app/api/v1/endpoints/uploads.py` — update imports and rewrite `download_file`:

```python
from app.api.deps import get_current_user, rate_limit
from app.services.rate_limiter import RateLimitResult
```

```python
@router.get("/files/{file_id}/download",
            response_class=StreamingResponse,
            responses={429: {"description": "Rate limit exceeded"}})
async def download_file(
    file_id: str,
    rl: Optional[RateLimitResult] = Depends(rate_limit("read")),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Download an audio file by ID.
    """
    repo = AudioFileRepository(db)
    file = await repo.get_by_id(file_id, str(current_user.id))
    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )
    try:
        stream = await storage.stream_blob(file.blob.file_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found on disk",
        )
    response_headers = {"Content-Disposition": f'attachment; filename="{file.filename}"'}
    if rl is not None:
        response_headers.update(rl.headers())
    return StreamingResponse(
        stream,
        media_type=file.blob.mime_type,
        headers=response_headers,
    )
```

(`Optional` is already imported in both files.)

- [x] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limit.py -v
```

Expected: PASS (9 tests).

- [x] **Step 5: Restart the container (integration tests touched the DB)**

```bash
docker compose restart app
```

- [x] **Step 6: Commit**

```bash
git add app/api/v1/endpoints/requests.py app/api/v1/endpoints/uploads.py tests/test_rate_limit.py
git commit -m "feat(api): merge rate-limit headers on raw-Response routes"
```

---

### Task 9: Full-suite verification & DoD check

**Files:** none (verification only)

- [x] **Step 1: Run the complete suite**

```bash
docker compose exec app pytest -v
```

Expected: all tests pass — the existing suite (uninitialized Redis → fail open) plus the new ones: 1 config (M1) + 1 breaker config (M2) + 9 redis-client + 7 breaker + 11 rate-limiter unit (7 math + 4 Lua path) + 6 deps unit + 9 rate-limit integration.

- [x] **Step 2: Restart the container (mandatory after a full-suite run)**

```bash
docker compose restart app
```

- [x] **Step 3: Manual degraded-mode sanity check (breaker in play, no fallback yet)**

```bash
docker compose stop redis
docker compose restart app
# hit a limited endpoint 4 times, then once more:
curl -s -i -X POST http://localhost:8000/api/v1/auth/login -d "username=a@b.c&password=x" | head -1   # repeat 5x — all 400 (fail open, no 429)
docker compose start redis
```

Expected: with Redis down, the breaker opens after 3 connection failures and every request passes (fail open — M4 makes this enforced-but-local). No 500s. Start redis again afterwards.

- [x] **Step 4: DoD checklist**

- `docker compose up` from clean clone works: confirmed during Tasks 6–8 (compose redis healthy, app boots).
- Tests pass in Docker: confirmed in Step 1.
- Swagger reflects the changes: `tests/test_openapi_documents_429_on_limited_routes` asserts the 429 responses; spot-check `/docs` shows 429 on the limited operations.
- No unrelated files touched: `git diff --stat dev` should show only `app/core/config.py`, `app/core/redis.py`, `app/services/rate_limiter.py` (new), `app/api/deps.py`, `app/api/v1/endpoints/auth.py`, `app/api/v1/endpoints/uploads.py`, `app/api/v1/endpoints/requests.py`, `.env.example`, `tests/test_config.py`, `tests/test_redis_client.py`, `tests/test_rate_limiter.py` (new), `tests/test_rate_limit_deps.py` (new), `tests/test_rate_limit.py` (new), plus this plan doc.
- Coverage: `docker compose exec app pytest tests/test_rate_limiter.py tests/test_rate_limit_deps.py --cov=app.services.rate_limiter --cov-report=term` — `app/services/rate_limiter.py` above 80%.
- Known limitation accepted (recorded in Global Constraints): 401/404/400 responses raised by route bodies carry no `X-RateLimit-*` headers; the request is still counted.

- [x] **Step 5: Final commit (only if anything is uncommitted)**

```bash
git status --short
```

Expected: clean tree (only the untracked `docs/research/` from before this milestone).

---

## Deviations from this plan (recorded post-implementation)

- **`app/main.py` `http_exception_handler` gained `headers=exc.headers`** (not planned here). Without it, the custom `HTTPException` handler stripped the 429's `Retry-After`/`X-RateLimit-*` headers, breaking spec §4.5. It is a no-op for every other path (`headers=None` on `JSONResponse`). Verified load-bearing by `test_sixth_login_within_window_gets_429` asserting `retry-after` on the response.
- **`execute_redis()` uses a direct `if _client is None or _breaker is None: raise RedisUnavailable(...)` guard** instead of Task 2's `try/except RuntimeError` wrapper around `get_breaker()`/`get_redis()`. Behaviorally identical (uninitialized → `RedisUnavailable`); Task 2's `test_execute_redis_uninitialized_raises_redis_unavailable` covers it. Accepted as the implementer's simpler form.

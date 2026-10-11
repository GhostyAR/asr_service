# Redis M4 — In-Process Fallback Limiter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** While Redis is unavailable (breaker open or connection failures), keep rate limits enforced by an in-process fixed-window limiter (same tiers, same limits, same window semantics), and mark every such response with `X-RateLimit-Degraded: true`.

**Architecture:** `app/services/rate_limiter.py` gains an `InProcessRateLimiter` — an `OrderedDict` LRU (`identity → {tier: (window_start, count)}`, cap 10,000 identities) that reuses the module's existing pure window math (`window_start`, `RateLimitResult.from_window`) and raises the same `RateLimitExceeded`, so `app/api/deps.py`'s `_enforce` maps both paths through one 429/header block. The Redis path stays untouched: on `RedisUnavailable` (except the new `RedisNotInitialized` subclass, which keeps today's fail-open) `_enforce` retries against the in-process singleton and flags the result `degraded=True`; `RateLimitResult.headers()` renders that flag as `X-RateLimit-Degraded: true`, so the three raw-`Response` routes pick it up with zero changes to their merge code.

**Tech Stack:** stdlib only (`collections.OrderedDict`, `dataclasses`). No new packages, no new env vars.

**Spec:** `docs/superpowers/specs/2026-10-10-redis-rate-limit-cache-design.md` (§5 breaker & degraded mode, §8 testing, §9-M4)
**Branch:** Q6 decision — first merge `feat/redis-breaker` into `dev` (local merge, no direct push to `dev`), then `git checkout -b feat/redis-fallback dev`; all M4 work happens on `feat/redis-fallback`.

## Global Constraints

- Tests run **only inside Docker**: `docker compose exec app pytest`. Never run pytest locally (CLAUDE.md).
- **After any test run that touched the DB or any full-suite run, restart the container**: `docker compose restart app`. The suite drops all DB tables (CLAUDE.md).
- No `print()`; no new logging from the fallback (Q5: the breaker already logs one WARNING per state change; per-request fallback logs would spam). Python 3.12; async-only access.
- **Decided behaviors (grilling session 2026-10-11):**
  - **Fallback triggers on any `RedisUnavailable` except `RedisNotInitialized`** (Q7a): breaker-open AND raw connection failures both count in-process from the first failed request; only "client never initialized" (pre-lifespan / tests without the lifespan) keeps the M3 fail-open (return `None`, no headers). Mechanism: `app/core/redis.py` gains `class RedisNotInitialized(RedisUnavailable)`; `execute_redis()` raises it when `_client is None or _breaker is None`.
  - **Degraded flag rides in the result** (Q1a): `RateLimitResult` gains `degraded: bool = False`; `headers()` appends `X-RateLimit-Degraded: "true"` when `True`. The raw-`Response` routes (`/requests/statuses`, `/uploads/files/{id}/download`, `/requests/{id}/download`) already merge `rl.headers()` — they get the header with **zero code changes**; do not touch them.
  - **Structure** (Q2b): `OrderedDict[identity] → {tier: (window_start, count)}`; LRU touch on every request for that identity; eviction drops an identity's whole state (its next request starts a fresh window). When Redis recovers the structure is simply left unused — no clearing logic.
  - **No lock** (Q3): the counter update has no `await` point and runs only on the event-loop thread (all rate-limited endpoints and `_enforce` are async), so it cannot interleave. This reasoning goes verbatim into the class docstring as the tripwire.
  - **Cap is a module constant** (Q4): `_FALLBACK_MAX_IDENTITIES = 10_000`. No new `Settings` fields, no `.env.example` changes.
  - **No logging** from the fallback (Q5).
  - Spec §5 accuracy caveats (counters lost on restart; not shared across replicas) are recorded in the class docstring, not acted on.
- **M4 does not touch:** the Redis-path behavior of `check_rate_limit()` (unchanged when Redis is healthy), the cache helper (M5 makes it a no-op in degraded mode — nothing to do here), compose files, config, or any M3 route decorators.
- **Known consequence (Q7a):** the M3 deps test `test_redis_unavailable_fails_open_without_headers` asserts the old contract (plain `RedisUnavailable` → fail open). After M4 a plain `RedisUnavailable` means *fallback*; Task 4 rewrites that test. `tests/test_redis_client.py`'s `test_execute_redis_uninitialized_raises_redis_unavailable` stays valid (`RedisNotInitialized` is-a `RedisUnavailable`).
- **M2/M3 interfaces consumed (do not rename):** `app/core/redis.py`: `execute_redis(op)`, `RedisUnavailable`, `init_redis()`, `close_redis()`, module globals `_client` / `_breaker`. `app/services/rate_limiter.py`: `limit_for(tier) -> int` (raises `ValueError` on unknown tier), `window_start(now, window_seconds) -> int`, `RateLimitResult` (fields `limit`, `remaining`, `reset_epoch`; classmethod `from_window(limit, count, window_start, window_seconds)`; methods `headers() -> dict[str, str]`, `retry_after(now) -> int`), `RateLimitExceeded(Exception)` with `.result`, `check_rate_limit(tier, identity, clock=time.time) -> RateLimitResult` (async; raises `RateLimitExceeded`, propagates `RedisUnavailable`). `app/api/deps.py`: `_enforce(tier, identity, response) -> Optional[RateLimitResult]`, `rate_limit(tier)` factory.
- **Test-suite isolation (as in M3):** files other than the new degraded test never initialize Redis → `RedisNotInitialized` → fail open → untouched behavior. The fallback singleton must never leak counters between tests: unit tests instantiate fresh `InProcessRateLimiter` objects (no global state touched); the degraded integration fixture swaps `rate_limiter._FALLBACK` via `monkeypatch` (auto-restored).
- Swagger needs no changes: 429 is already documented on every limited route (M3); `X-RateLimit-Degraded` is a runtime header the spec does not require in OpenAPI.
- Coverage target per CLAUDE.md: >80% on `app/services/rate_limiter.py` additions.

---

### Task 1: `RedisNotInitialized` — distinguish "never configured" from "unavailable"

**Files:**
- Modify: `app/core/redis.py` (add subclass below `RedisUnavailable`; one raise-site change in `execute_redis`)
- Test: `tests/test_redis_client.py` (extend)

**Interfaces:**
- Consumes: nothing new.
- Produces: `class RedisNotInitialized(RedisUnavailable)` — raised by `execute_redis()` only when the client/breaker is `None`. Task 4's `_enforce` catches this class first, then plain `RedisUnavailable`. Existing `pytest.raises(RedisUnavailable)` assertions keep passing (subclass).

**Branch setup (Step 0):**

```bash
git checkout dev
git merge --no-ff feat/redis-breaker
git checkout -b feat/redis-fallback
```

Verify: `git log --oneline -3` shows the M3 merge commit on `feat/redis-fallback`. Do not push `dev`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_redis_client.py` (its autouse fixture resets `_client`/`_breaker` around every test; `RedisUnavailable`, `execute_redis`, `pytest` already imported there — add `RedisNotInitialized` to the import line):

```python
@pytest.mark.asyncio
async def test_execute_redis_uninitialized_raises_redis_not_initialized():
    async def op(client):
        return "ok"

    with pytest.raises(RedisNotInitialized):
        await execute_redis(op)
```

- [ ] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_redis_client.py -v
```

Expected: FAIL/ERROR — `AttributeError: module 'app.core.redis' has no attribute 'RedisNotInitialized'` (or ImportError from the updated import line).

- [ ] **Step 3: Add the subclass and switch the raise site**

In `app/core/redis.py`, directly below the existing `RedisUnavailable` class:

```python
class RedisNotInitialized(RedisUnavailable):
    """RedisUnavailable specifically because the client was never created.

    Distinguished so the rate limiter can keep failing open in processes
    that never ran the lifespan (tests, pre-lifespan window) instead of
    engaging the M4 in-process fallback.
    """
```

Then in `execute_redis()`, change the guard's raised exception:

```python
    if _client is None or _breaker is None:
        raise RedisNotInitialized("Redis client not initialized")
```

Nothing else in the file changes (breaker-open and connection failures still raise plain `RedisUnavailable`).

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_redis_client.py tests/test_breaker.py tests/test_rate_limiter.py -v
```

Expected: PASS — including the M3-era `test_execute_redis_uninitialized_raises_redis_unavailable` (subclass satisfies it).

- [ ] **Step 5: Commit**

```bash
git add app/core/redis.py tests/test_redis_client.py
git commit -m "feat(core): RedisNotInitialized subclass distinguishes never-configured from degraded"
```

---

### Task 2: `RateLimitResult.degraded` — the flag rides in the result

**Files:**
- Modify: `app/services/rate_limiter.py` (dataclass field + `from_window` kwarg + `headers()`)
- Test: `tests/test_rate_limiter.py` (extend)

**Interfaces:**
- Consumes: existing `RateLimitResult` dataclass.
- Produces: `RateLimitResult(limit, remaining, reset_epoch, degraded: bool = False)` — all existing constructions keep working (keyword or positional first-three). `from_window(limit, count, window_start, window_seconds, degraded: bool = False)`. `headers()` appends `"X-RateLimit-Degraded": "true"` only when `degraded`. Tasks 3–5 rely on exactly this; the raw-`Response` routes consume it untouched.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_rate_limiter.py`:

```python
def test_result_headers_include_degraded_only_when_flagged():
    plain = RateLimitResult(limit=5, remaining=0, reset_epoch=180)
    assert "X-RateLimit-Degraded" not in plain.headers()

    degraded = RateLimitResult(limit=5, remaining=0, reset_epoch=180, degraded=True)
    assert degraded.headers()["X-RateLimit-Degraded"] == "true"
```

- [ ] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: FAIL — `TypeError: unexpected keyword argument 'degraded'`.

- [ ] **Step 3: Add the field**

In `app/services/rate_limiter.py`, update the dataclass and `from_window`:

```python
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
```

`retry_after` is untouched.

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limiter.py tests/test_rate_limit_deps.py -v
```

Expected: PASS — all existing tests construct `RateLimitResult` without `degraded` and default to `False`.

- [ ] **Step 5: Commit**

```bash
git add app/services/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat(services): RateLimitResult.degraded flag renders X-RateLimit-Degraded"
```

---

### Task 3: `InProcessRateLimiter` — fallback fixed-window counter (same math, same limits)

**Files:**
- Modify: `app/services/rate_limiter.py` (module docstring line, imports, class + singleton + async wrapper appended)
- Test: `tests/test_rate_limiter.py` (extend)

**Interfaces:**
- Consumes: `limit_for`, `window_start`, `RateLimitResult.from_window`, `RateLimitExceeded` (same module); `settings.RATE_LIMIT_WINDOW_SECONDS`; `settings` tier limits via `limit_for`.
- Produces (Task 4 and Task 5 rely on these exact names):
  - `class InProcessRateLimiter(clock: Callable[[], float] = time.time, max_identities: int = _FALLBACK_MAX_IDENTITIES)` with `def check(tier: str, identity: str) -> RateLimitResult` (synchronous) — raises `RateLimitExceeded(result)` when over limit; results always carry `degraded=True`.
  - module constant `_FALLBACK_MAX_IDENTITIES = 10_000`
  - module singleton `_FALLBACK = InProcessRateLimiter()` (tests swap it via `monkeypatch`)
  - `async def fallback_check_rate_limit(tier: str, identity: str) -> RateLimitResult` — awaits nothing itself (sync `check` under the `async` skin) but is async so `_enforce` handles both paths with the same shape; raises the same exceptions as `check_rate_limit`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_rate_limiter.py` (add `InProcessRateLimiter` to the existing `from app.services.rate_limiter import (...)` block):

```python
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

    fresh = limiter.check("auth", "b")  # evicted → fresh window again
    assert fresh.remaining == 4

    kept = limiter.check("auth", "a")  # "a" was touched, still counted
    assert kept.remaining == 2  # 3rd request in its window


def test_fallback_parity_with_redis_path(monkeypatch):
    """Same request sequence → same limit/remaining/reset on both paths."""
    fake = _CountingFakeRedis()

    async def fake_execute(op):
        return await op(fake)

    monkeypatch.setattr(rate_limiter, "execute_redis", fake_execute)
    clock = lambda: 125.0  # noqa: E731 — readability over a named def here
    limiter = InProcessRateLimiter(clock=clock)

    redis_results = [
        rate_limiter.check_rate_limit("auth", "1.2.3.4", clock=clock)
        for _ in range(5)
    ]
    fallback_results = [limiter.check("auth", "1.2.3.4") for _ in range(5)]

    assert [(r.limit, r.remaining, r.reset_epoch) for r in redis_results] == [
        (r.limit, r.remaining, r.reset_epoch) for r in fallback_results
    ]
```

Note: `test_check_rate_limit_*` (M3's 4 Lua tests, using `_FakeRedis` + `_patch_execute`) is untouched; `_CountingFakeRedis` is a separate class for the parity test only.

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limiter.py -v
```

Expected: FAIL/ERROR — `ImportError: cannot import name 'InProcessRateLimiter'`.

- [ ] **Step 3: Implement the class, singleton, and wrapper**

In `app/services/rate_limiter.py`:

Update the module docstring's first line from "…(Redis path; in-process fallback arrives in M4)." to "…(Redis path + in-process fallback path)." (keep the rest of the docstring).

Add to the imports at the top:

```python
from collections import OrderedDict
```

Append at the end of the module:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limiter.py tests/test_rate_limit_deps.py -v
```

Expected: PASS — 6 new fallback tests plus all existing ones (nothing on the Redis path changed).

- [ ] **Step 5: Commit**

```bash
git add app/services/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat(services): InProcessRateLimiter fixed-window fallback (LRU, cap 10k)"
```

---

### Task 4: `_enforce` fallback wiring — degraded mode replaces fail-open

**Files:**
- Modify: `app/api/deps.py` (imports; rewrite `_enforce`; the `rate_limit` factory and both closures are untouched)
- Test: `tests/test_rate_limit_deps.py` (rewrite one stale test, add two)

**Interfaces:**
- Consumes: Task 1's `RedisNotInitialized`; Task 3's `fallback_check_rate_limit`; M3's `check_rate_limit`, `RateLimitExceeded`, `RateLimitResult`.
- Produces: `_enforce(tier, identity, response)` with the final M4 contract — `RedisNotInitialized` → `None` (fail open, no headers); plain `RedisUnavailable` → in-process count, degraded result; `RateLimitExceeded` from either path → `HTTPException(429, "Rate limit exceeded", headers=X-RateLimit-* + Retry-After)`; else sets `rl_result.headers()` on the injected response and returns the result. The `rate_limit(tier)` factory signature and behavior are unchanged.

- [ ] **Step 1: Write the failing tests**

In `tests/test_rate_limit_deps.py`:

Add to the imports at the top:

```python
from app.core.redis import RedisNotInitialized, RedisUnavailable
```

(replacing the existing `from app.core.redis import RedisUnavailable` line)

Extend the `make_result` helper to accept `degraded`:

```python
def make_result(limit=5, remaining=3, degraded=False) -> RateLimitResult:
    return RateLimitResult(
        limit=limit, remaining=remaining, reset_epoch=180, degraded=degraded
    )
```

**Replace** the M3 test `test_redis_unavailable_fails_open_without_headers` (its assertion — plain `RedisUnavailable` → fail open — is now wrong; Q7a makes plain `RedisUnavailable` mean *fallback*) **with these three tests**:

```python
@pytest.mark.asyncio
async def test_redis_unavailable_falls_back_and_flags_degraded(monkeypatch):
    seen = {}

    async def fake_check(tier, identity):
        raise RedisUnavailable("breaker open")

    async def fake_fallback(tier, identity):
        seen["tier"] = tier
        seen["identity"] = identity
        return make_result(degraded=True)

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    monkeypatch.setattr(deps, "fallback_check_rate_limit", fake_fallback)

    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert seen == {"tier": "auth", "identity": "203.0.113.9"}
    assert returned is not None and returned.degraded is True
    assert response.headers["x-ratelimit-limit"] == "5"
    assert response.headers["x-ratelimit-degraded"] == "true"


@pytest.mark.asyncio
async def test_redis_not_initialized_fails_open(monkeypatch):
    async def fake_check(tier, identity):
        raise RedisNotInitialized("Redis client not initialized")

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)

    response = Response()
    returned = await deps.rate_limit("auth")(request=make_request(), response=response)

    assert returned is None
    assert "x-ratelimit-limit" not in response.headers


@pytest.mark.asyncio
async def test_fallback_over_limit_raises_429_with_degraded_header(monkeypatch):
    async def fake_check(tier, identity):
        raise RedisUnavailable("breaker open")

    async def fake_fallback(tier, identity):
        raise RateLimitExceeded(make_result(limit=5, remaining=0, degraded=True))

    monkeypatch.setattr(deps, "check_rate_limit", fake_check)
    monkeypatch.setattr(deps, "fallback_check_rate_limit", fake_fallback)

    with pytest.raises(HTTPException) as ei:
        await deps.rate_limit("auth")(request=make_request(), response=Response())

    assert ei.value.status_code == 429
    assert ei.value.detail == "Rate limit exceeded"
    assert ei.value.headers["X-RateLimit-Degraded"] == "true"
    assert ei.value.headers["X-RateLimit-Limit"] == "5"
    assert int(ei.value.headers["Retry-After"]) >= 1
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_rate_limit_deps.py -v
```

Expected: FAIL — `fallback_check_rate_limit` doesn't exist on `deps` yet (`AttributeError` in `monkeypatch.setattr`), and `RedisNotInitialized` doesn't exist yet if Task 1 wasn't completed first (it must be — see dependency note above).

- [ ] **Step 3: Rewire `_enforce`**

In `app/api/deps.py`, update the import lines at the top:

```python
from app.core.redis import RedisNotInitialized, RedisUnavailable
```

and add `fallback_check_rate_limit` to the rate_limiter import block:

```python
from app.services.rate_limiter import (
    RateLimitExceeded,
    RateLimitResult,
    check_rate_limit,
    fallback_check_rate_limit,
    limit_for,
)
```

Replace the whole `_enforce` function with:

```python
async def _enforce(
    tier: str, identity: str, response: Response
) -> Optional[RateLimitResult]:
    """Run the limiter for one request; map outcomes to HTTP behavior."""
    try:
        try:
            rl_result = await check_rate_limit(tier, identity)
        except RedisNotInitialized:
            # Redis was never configured in this process (pre-lifespan or
            # test runs without the lifespan): no counters anywhere — fail
            # open exactly as before M4.
            return None
        except RedisUnavailable:
            # Degraded mode (M4): Redis is unreachable or the breaker is
            # open. Count in-process so limits still apply; the fallback's
            # results are flagged degraded.
            rl_result = await fallback_check_rate_limit(tier, identity)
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
```

(One 429 mapping serves both paths: the degraded 429 carries `X-RateLimit-Degraded: true` because the fallback's results are flagged; the healthy-path 429 is unchanged. `time` and `Optional` are already imported.)

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limit_deps.py tests/test_rate_limiter.py -v
```

Expected: PASS — all deps tests (old ones unchanged: auth-tier keying, user-tier keying, over-limit 429, unknown-tier factory) plus the three new/rewritten ones.

- [ ] **Step 5: Commit**

```bash
git add app/api/deps.py tests/test_rate_limit_deps.py
git commit -m "feat(api): degraded-mode fallback limiter with X-RateLimit-Degraded"
```

---

### Task 5: Degraded-mode integration tests (real breaker, real HTTP, dead Redis)

**Files:**
- Test: `tests/test_rate_limit_degraded.py` (new file)

**Interfaces:**
- Consumes: everything from Tasks 1–4 through the real app (no monkeypatching of limiter internals beyond the fixture's `_FALLBACK` swap); conftest fixtures `client` (DB-backed `httpx.AsyncClient`), `test_user`, `fake_object_store`; `settings.REDIS_URL` / `RATE_LIMIT_HEAVY_PER_MIN=10` / `RATE_LIMIT_READ_PER_MIN=120`.
- Produces: the first HTTP-level degraded coverage the spec §8 asks for (dead Redis URL → counts still enforced locally + `X-RateLimit-Degraded: true`).

**Mechanics (Q8, agreed):** the autouse fixture monkeypatches `settings.REDIS_URL` to `redis://127.0.0.1:1/0` (closed port → instant connection-refused, no 50ms hangs) and calls `init_redis()` so a real client + breaker exist. Every limiter op then fails: requests 1–3 pay one connection error each (breaker records them and trips on the 3rd), and `_enforce` routes **every** request through the in-process fallback (Q7a covers connection failures, not just breaker-open). After the 3rd request the breaker is OPEN and stays open for its 15s cooldown — far longer than this test runs. `monkeypatch` restores `settings.REDIS_URL` and `rate_limiter._FALLBACK` automatically at teardown; `close_redis()` resets `_client`/`_breaker`.

The `auth_headers` helper (3 pure lines) is duplicated here rather than imported from `tests/test_rate_limit.py` — keeping test files decoupled beats a cross-module import for a helper this small.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_rate_limit_degraded.py`:

```python
"""Integration tests for M4's degraded mode (in-process fallback limiter).

Forces the real breaker into play by pointing REDIS_URL at a closed port:
every limiter op raises RedisUnavailable, so every request is counted by
the InProcessRateLimiter and responses carry X-RateLimit-Degraded: true.
"""
import io

import pytest
import pytest_asyncio

import app.core.redis as redis_module
import app.services.rate_limiter as rate_limiter_module
from app.core.config import settings
from app.core.security import create_access_token


@pytest_asyncio.fixture(autouse=True)
async def degraded_redis(monkeypatch):
    """Real Redis client aimed at a dead port; fresh fallback state."""
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    redis_module._client = None
    redis_module._breaker = None
    monkeypatch.setattr(
        rate_limiter_module, "_FALLBACK", rate_limiter_module.InProcessRateLimiter()
    )
    await redis_module.init_redis()
    yield
    await redis_module.close_redis()


def auth_headers(user) -> dict:  # same helper as test_rate_limit.py, kept local
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})"
    }


@pytest.mark.asyncio
async def test_degraded_uploads_still_enforced(client, test_user, fake_object_store):
    file_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    for _ in range(10):
        resp = await client.post(
            "/api/v1/uploads/upload",
            headers=auth_headers(test_user),
            files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
        )
        assert resp.status_code == 201  # fallback passed the request through
        assert resp.headers["x-ratelimit-limit"] == "10"
        assert resp.headers["x-ratelimit-degraded"] == "true"

    eleventh = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
    )

    assert eleventh.status_code == 429
    assert eleventh.json() == {"detail": "Rate limit exceeded"}
    assert eleventh.headers["x-ratelimit-limit"] == "10"
    assert eleventh.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(eleventh.headers["retry-after"]) <= 60
    assert eleventh.headers["x-ratelimit-degraded"] == "true"


@pytest.mark.asyncio
async def test_degraded_read_headers(client, test_user):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert resp.headers["x-ratelimit-degraded"] == "true"


@pytest.mark.asyncio
async def test_degraded_raw_route_headers(client, test_user):
    # Raw-Response routes merge rl.headers() themselves (M3); the degraded
    # flag must reach them through the result object, with no code change.
    resp = await client.get(
        "/api/v1/requests/statuses", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert resp.headers["x-ratelimit-degraded"] == "true"
```

- [ ] **Step 2: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_rate_limit_degraded.py -v
```

Expected: PASS (3 tests). These tests are written after the implementation (Tasks 1–4), so they should pass immediately; if the 11th upload does **not** get 429, suspect the fixture (fallback state not fresh, or Redis not dead) — do not weaken the assertions.

- [ ] **Step 3: Confirm the existing suite is unaffected**

```bash
docker compose exec app pytest tests/test_rate_limit.py tests/test_rate_limit_deps.py tests/test_redis_client.py tests/test_auth_login.py -v
```

Expected: PASS — files that never initialize Redis keep failing open (`RedisNotInitialized` → no headers, no counting).

- [ ] **Step 4: Restart the container (integration tests touched the DB)**

```bash
docker compose restart app
```

- [ ] **Step 5: Commit**

```bash
git add tests/test_rate_limit_degraded.py
git commit -m "test(integration): degraded mode enforces counts and flags X-RateLimit-Degraded"
```

---

### Task 6: Full-suite verification & DoD check

**Files:** none (verification only)

- [ ] **Step 1: Run the complete suite**

```bash
docker compose exec app pytest -v
```

Expected: all tests pass — the existing suite plus M4's additions (1 redis-client + 7 limiter math/fallback + 1 parity… net new test count: 1 in `test_redis_client.py`, 7 in `test_rate_limiter.py`, 3 in `test_rate_limit_deps.py`, 3 in `test_rate_limit_degraded.py`). The only intentionally **changed** existing test is `test_redis_unavailable_fails_open_without_headers` → rewritten as `test_redis_unavailable_falls_back_and_flags_degraded`.

- [ ] **Step 2: Restart the container (mandatory after a full-suite run)**

```bash
docker compose restart app
```

- [ ] **Step 3: Coverage check on the new service code**

```bash
docker compose exec app pytest tests/test_rate_limiter.py --cov=app.services.rate_limiter --cov-report=term
```

Expected: `app/services/rate_limiter.py` above 80%.

- [ ] **Step 4: DoD checklist**

- `docker compose up` from clean clone works: compose files untouched by M4; app boots against healthy Redis (Redis-path behavior unchanged).
- Tests pass in Docker: confirmed in Step 1.
- Swagger: no endpoint changes in M4; 429 was already documented on every limited route in M3 — nothing to add.
- No unrelated files touched: `git diff --stat dev` should show only `app/core/redis.py`, `app/services/rate_limiter.py`, `app/api/deps.py`, `tests/test_redis_client.py`, `tests/test_rate_limiter.py`, `tests/test_rate_limit_deps.py`, `tests/test_rate_limit_degraded.py` (new), plus this plan doc.
- Accuracy caveats recorded (docstring), `X-RateLimit-Degraded: true` on both under-limit and 429 degraded responses, Redis path untouched, existing suite untouched except the one rewritten deps test.

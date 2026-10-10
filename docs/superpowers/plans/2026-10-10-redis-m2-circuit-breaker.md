# Redis M2 — Circuit Breaker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a circuit breaker around the Redis client so connection-class failures trip a closed→open→half-open state machine, and expose `execute_redis()` as the single breaker-guarded execution path for the limiter (M3) and cache (M5).

**Architecture:** The state machine lives in `app/core/breaker.py` as a pure-logic class with an injectable clock (no Redis import — unit-testable without any I/O). `app/core/redis.py` owns a breaker instance alongside the client and provides `execute_redis(op)`, which checks the breaker, runs the op, records success/failure, and raises a dedicated `RedisUnavailable` on unavailability. No endpoint or compose changes.

**Tech Stack:** Python stdlib only for the breaker (enum + injectable clock); redis-py exceptions for classification.

**Spec:** `docs/superpowers/specs/2026-10-10-redis-rate-limit-cache-design.md` (§5)
**Branch:** if M1 is already merged to `dev`, branch `feat/redis-breaker` from `dev`; otherwise continue on `feat/redis-cache-layer`.

## Global Constraints

- Tests run **only inside Docker**: `docker compose exec app pytest`. Never run pytest locally.
- **After any test-suite run, restart the container** (`docker compose restart app`) — the suite drops all DB tables.
- No `print()` — use `logging.getLogger(__name__)`, matching existing modules.
- Python 3.12; async-only DB/Redis access; no sync sessions.
- M1 interfaces this plan consumes (from `app/core/redis.py`): `await init_redis() -> redis.asyncio.Redis` (idempotent), `get_redis() -> redis.asyncio.Redis` (raises `RuntimeError` uninitialized), `await close_redis() -> None`; module global `_client`; settings fields `REDIS_URL`, `REDIS_OP_TIMEOUT_MS` (50ms pool timeouts, `decode_responses=True`).
- Breaker parameters (spec §5): trips on **connection-class errors only** (`redis.exceptions.ConnectionError`/`TimeoutError`); command errors propagate and never trip; 3 consecutive failures → open; 15s cooldown; half-open admits a **single probe**; one WARNING log per state *change* (not per request).
- Boot behavior unchanged: the lifespan startup ping stays breaker-unaware (it is a boot diagnostic, not a runtime op).

---

### Task 1: Breaker settings fields + `.env.example`

**Files:**
- Modify: `app/core/config.py` (add 2 fields to `Settings`)
- Modify: `.env.example` (append 2 lines to the Redis section)
- Test: `tests/test_config.py` (extend; created in M1)

**Interfaces:**
- Consumes: existing `Settings` class
- Produces: `settings.BREAKER_FAILURE_THRESHOLD: int` (default `3`), `settings.BREAKER_COOLDOWN_SECONDS: float` (default `15.0`) — Task 3 reads both.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
def test_breaker_settings_defaults(monkeypatch):
    for var in ("BREAKER_FAILURE_THRESHOLD", "BREAKER_COOLDOWN_SECONDS"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None)
    assert s.BREAKER_FAILURE_THRESHOLD == 3
    assert s.BREAKER_COOLDOWN_SECONDS == 15.0
```

- [ ] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: FAIL — `AttributeError` on `REDIS`-style missing field access (`BREAKER_FAILURE_THRESHOLD` not yet declared).

- [ ] **Step 3: Add the fields**

In `app/core/config.py`, inside `Settings` after the Redis block:

```python
    # Circuit breaker (M2) — trips on consecutive Redis connection failures
    BREAKER_FAILURE_THRESHOLD: int = Field(3, env="BREAKER_FAILURE_THRESHOLD")
    BREAKER_COOLDOWN_SECONDS: float = Field(15.0, env="BREAKER_COOLDOWN_SECONDS")
```

- [ ] **Step 4: Update `.env.example`**

Append to the Redis section:

```
# Circuit breaker: trips after N consecutive Redis connection failures,
# stays open for the cooldown, then admits a single probe.
BREAKER_FAILURE_THRESHOLD=3
BREAKER_COOLDOWN_SECONDS=15
```

- [ ] **Step 5: Run test to verify it passes**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: PASS (all tests in the file, including M1's).

- [ ] **Step 6: Commit**

```bash
git add app/core/config.py .env.example tests/test_config.py
git commit -m "feat(config): circuit breaker threshold and cooldown settings"
```

---

### Task 2: `CircuitBreaker` state machine (pure logic)

**Files:**
- Create: `app/core/breaker.py`
- Test: `tests/test_breaker.py` (new file)

**Interfaces:**
- Consumes: nothing (stdlib only)
- Produces (Task 3 and later milestones rely on these exact names):
  - `BreakerState(str, Enum)` with members `CLOSED`, `OPEN`, `HALF_OPEN`
  - `CircuitBreaker(failure_threshold: int, cooldown_seconds: float, clock: Callable[[], float] = time.monotonic)`
  - `.state -> BreakerState`
  - `.allow() -> bool` (performs the open→half-open transition when cooldown has elapsed; half-open admits exactly one caller)
  - `.record_success() -> None` (resets failure count; closes from half-open)
  - `.record_failure() -> None` (counts consecutive failures; reopens from half-open with cooldown restart)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_breaker.py`:

```python
"""Unit tests for the circuit breaker state machine (fake clock, no Redis)."""
from app.core.breaker import BreakerState, CircuitBreaker


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_breaker(threshold=3, cooldown=15.0):
    clock = FakeClock()
    return CircuitBreaker(failure_threshold=threshold, cooldown_seconds=cooldown, clock=clock), clock


def test_starts_closed_and_allows():
    breaker, _ = make_breaker()
    assert breaker.state == BreakerState.CLOSED
    assert breaker.allow() is True


def test_opens_after_threshold_consecutive_failures():
    breaker, _ = make_breaker(threshold=3)
    for _ in range(3):
        breaker.record_failure()
    assert breaker.state == BreakerState.OPEN
    assert breaker.allow() is False


def test_success_resets_consecutive_failures():
    breaker, _ = make_breaker(threshold=3)
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == BreakerState.CLOSED


def test_stays_open_until_cooldown_elapses():
    breaker, clock = make_breaker(cooldown=15.0)
    for _ in range(3):
        breaker.record_failure()
    clock.advance(14.9)
    assert breaker.allow() is False
    clock.advance(0.2)
    assert breaker.allow() is True
    assert breaker.state == BreakerState.HALF_OPEN


def test_half_open_admits_single_probe():
    breaker, clock = make_breaker()
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    assert breaker.allow() is False


def test_half_open_success_closes():
    breaker, clock = make_breaker()
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    breaker.record_success()
    assert breaker.state == BreakerState.CLOSED
    assert breaker.allow() is True


def test_half_open_failure_reopens_and_restarts_cooldown():
    breaker, clock = make_breaker(cooldown=15.0)
    for _ in range(3):
        breaker.record_failure()
    clock.advance(16.0)
    assert breaker.allow() is True
    clock.advance(10.0)
    breaker.record_failure()
    assert breaker.state == BreakerState.OPEN
    clock.advance(10.0)
    assert breaker.allow() is False
    clock.advance(5.1)
    assert breaker.allow() is True
    assert breaker.state == BreakerState.HALF_OPEN
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_breaker.py -v
```

Expected: FAIL/ERROR with `ModuleNotFoundError: No module named 'app.core.breaker'`.

- [ ] **Step 3: Write the module**

Create `app/core/breaker.py`:

```python
"""Circuit breaker state machine for Redis operations.

Pure logic — no Redis import, no I/O. The clock is injectable so tests can
advance time deterministically. Single-process: state transitions happen
synchronously between awaits, so no locking is needed on one event loop.
"""
import logging
import time
from enum import Enum
from typing import Callable

logger = logging.getLogger(__name__)


class BreakerState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """closed -> (threshold consecutive failures) -> open -> (cooldown) -> half-open.

    Half-open admits exactly one probe: success closes the breaker, failure
    reopens it and restarts the cooldown.
    """

    def __init__(
        self,
        failure_threshold: int,
        cooldown_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    @property
    def state(self) -> BreakerState:
        return self._state

    def _transition(self, new_state: BreakerState) -> None:
        logger.warning(f"Circuit breaker {self._state.value} -> {new_state.value}")
        self._state = new_state

    def allow(self) -> bool:
        """May a Redis op be attempted now?"""
        if self._state == BreakerState.OPEN:
            if self._clock() - self._opened_at >= self._cooldown_seconds:
                self._transition(BreakerState.HALF_OPEN)
                self._probe_in_flight = False
            else:
                return False
        if self._state == BreakerState.HALF_OPEN:
            if self._probe_in_flight:
                return False
            self._probe_in_flight = True
            return True
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._probe_in_flight = False
        if self._state != BreakerState.CLOSED:
            self._transition(BreakerState.CLOSED)

    def record_failure(self) -> None:
        if self._state == BreakerState.HALF_OPEN:
            self._probe_in_flight = False
            self._opened_at = self._clock()
            self._transition(BreakerState.OPEN)
            return
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._opened_at = self._clock()
            self._transition(BreakerState.OPEN)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_breaker.py -v
```

Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add app/core/breaker.py tests/test_breaker.py
git commit -m "feat(core): circuit breaker state machine with injectable clock"
```

---

### Task 3: Integrate breaker into `app/core/redis.py` — `execute_redis()` + `RedisUnavailable`

**Files:**
- Modify: `app/core/redis.py`
- Test: `tests/test_redis_client.py` (extend; created in M1)

**Interfaces:**
- Consumes: `CircuitBreaker`, `BreakerState` from `app/core/breaker` (Task 2); `settings.BREAKER_FAILURE_THRESHOLD`, `settings.BREAKER_COOLDOWN_SECONDS` (Task 1); M1's `_client` / `init_redis()` / `get_redis()` / `close_redis()`.
- Produces (M3 rate limiter and M5 cache depend on these exact names):
  - `class RedisUnavailable(Exception)`
  - `await execute_redis(op) -> T` where `op: async def op(client: redis.asyncio.Redis) -> T` — raises `RedisUnavailable` when the breaker is open/probe-taken or on connection-class failure; command errors propagate unchanged
  - `get_breaker() -> CircuitBreaker` (raises `RuntimeError` uninitialized)

- [ ] **Step 1: Extend the test fixture and write the failing tests**

In `tests/test_redis_client.py`, replace the autouse fixture so it also resets the breaker global:

```python
@pytest.fixture(autouse=True)
def fresh_client():
    """Start and end every test uninitialized, regardless of test order."""
    redis_module._client = None
    redis_module._breaker = None
    yield
    redis_module._client = None
    redis_module._breaker = None
```

Add the new imports at the top of the file (`redis_module`, `settings`, and `init_redis` are already imported there from M1 — do not duplicate them):

```python
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.breaker import BreakerState
from app.core.redis import RedisUnavailable, execute_redis, get_breaker
```

Append the tests:

```python
@pytest.mark.asyncio
async def test_execute_redis_returns_op_result():
    await init_redis()

    async def op(client):
        return "ok"

    assert await execute_redis(op) == "ok"


@pytest.mark.asyncio
async def test_execute_redis_opens_breaker_after_threshold_and_short_circuits():
    await init_redis()
    breaker = get_breaker()

    async def failing_op(client):
        raise RedisConnectionError("connection refused")

    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(RedisUnavailable):
            await execute_redis(failing_op)
    assert breaker.state == BreakerState.OPEN

    called = False

    async def any_op(client):
        nonlocal called
        called = True
        return "x"

    with pytest.raises(RedisUnavailable):
        await execute_redis(any_op)
    assert called is False


@pytest.mark.asyncio
async def test_execute_redis_command_error_propagates_without_tripping():
    await init_redis()

    async def bad_op(client):
        raise ValueError("simulated command error")

    with pytest.raises(ValueError):
        await execute_redis(bad_op)
    assert get_breaker().state == BreakerState.CLOSED


@pytest.mark.asyncio
async def test_execute_redis_trips_on_unreachable_redis(monkeypatch):
    # Real sockets: port 1 on localhost is closed, so connect fails instantly.
    monkeypatch.setattr(settings, "REDIS_URL", "redis://127.0.0.1:1/0")
    await init_redis()

    async def op(client):
        await client.ping()
        return True

    for _ in range(settings.BREAKER_FAILURE_THRESHOLD):
        with pytest.raises(RedisUnavailable):
            await execute_redis(op)
    assert get_breaker().state == BreakerState.OPEN
```

(`init_redis` is already imported in this file from M1.)

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_redis_client.py -v
```

Expected: FAIL/ERROR — `ImportError: cannot import name 'RedisUnavailable' from 'app.core.redis'`.

- [ ] **Step 3: Update the module**

Replace `app/core/redis.py` content with:

```python
"""Async Redis client lifecycle + breaker-guarded execution.

The pool is built lazily by ``init_redis()`` (called in the app lifespan)
and torn down explicitly by ``close_redis()`` — redis.asyncio has no
destructor magic, so skipping the explicit close leaks connections.
All runtime Redis access goes through ``execute_redis()`` so the circuit
breaker sees every operation.
"""
import logging
from typing import Awaitable, Callable, TypeVar

import redis.asyncio as redis

from app.core.breaker import CircuitBreaker
from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

_client: redis.Redis | None = None
_breaker: CircuitBreaker | None = None


class RedisUnavailable(Exception):
    """Raised when Redis is unreachable or the circuit breaker is open."""


# redis-py's AuthenticationError subclasses ConnectionError, so a bad password
# also trips the breaker — acceptable here: a misconfigured Redis is unavailable.
_CONNECTION_ERRORS = (redis.ConnectionError, redis.TimeoutError)


async def init_redis() -> redis.Redis:
    """Create the shared client on an explicit pool (idempotent)."""
    global _client, _breaker
    if _client is None:
        timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
        pool = redis.ConnectionPool.from_url(
            settings.REDIS_URL,
            socket_timeout=timeout,
            socket_connect_timeout=timeout,
            decode_responses=True,
        )
        _client = redis.Redis(connection_pool=pool)
        _breaker = CircuitBreaker(
            failure_threshold=settings.BREAKER_FAILURE_THRESHOLD,
            cooldown_seconds=settings.BREAKER_COOLDOWN_SECONDS,
        )
    return _client


def get_redis() -> redis.Redis:
    """Return the initialized client; callers must not close it."""
    if _client is None:
        raise RuntimeError(
            "Redis client not initialized; call init_redis() in the app lifespan"
        )
    return _client


def get_breaker() -> CircuitBreaker:
    """Return the breaker bound to the current client (M3/M5 hook)."""
    if _breaker is None:
        raise RuntimeError("Redis client not initialized; call init_redis() first")
    return _breaker


async def close_redis() -> None:
    """Close the pool and reset to uninitialized (lifespan shutdown)."""
    global _client, _breaker
    if _client is not None:
        await _client.aclose()
        _client = None
    _breaker = None


async def execute_redis(op: Callable[[redis.Redis], Awaitable[T]]) -> T:
    """Run ``op(client)`` through the circuit breaker.

    Raises RedisUnavailable when the breaker is open (or a probe is already
    in flight) or when a connection-class error occurs. Command errors
    (e.g. WRONGTYPE) propagate unchanged and never trip the breaker.
    """
    breaker = get_breaker()
    if not breaker.allow():
        raise RedisUnavailable("Redis circuit breaker is open")
    client = get_redis()
    try:
        result = await op(client)
    except _CONNECTION_ERRORS as e:
        breaker.record_failure()
        raise RedisUnavailable(f"Redis connection failed: {e!r}") from e
    breaker.record_success()
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_redis_client.py tests/test_breaker.py -v
```

Expected: PASS (8 redis-client tests + 7 breaker tests). M1's four lifecycle tests still pass — the module keeps the same init/get/close contract.

- [ ] **Step 5: Restart the container (suite ran against tables it owns)**

```bash
docker compose restart app
```

- [ ] **Step 6: Commit**

```bash
git add app/core/redis.py tests/test_redis_client.py
git commit -m "feat(core): breaker-guarded execute_redis() with RedisUnavailable"
```

---

### Task 4: Full-suite verification & DoD check

**Files:** none (verification only)

- [ ] **Step 1: Run the complete suite**

```bash
docker compose exec app pytest -v
```

Expected: all tests pass, including the 12 new ones (1 config + 7 breaker + 4 execute_redis) and all M1 tests.

- [ ] **Step 2: Restart the container (mandatory after a suite run)**

```bash
docker compose restart app
```

- [ ] **Step 3: DoD checklist**

- `docker compose up` from clean clone works: unchanged from M1, but confirm the app still boots and logs `Redis connected at startup`.
- Tests pass in Docker: confirmed above.
- Swagger unchanged: M2 adds no endpoints — spot-check `/docs` shows no new/changed operations.
- No unrelated files touched: `git diff --stat` against the pre-M2 baseline should show only `app/core/config.py`, `app/core/breaker.py` (new), `app/core/redis.py`, `.env.example`, `tests/test_config.py`, `tests/test_breaker.py` (new), `tests/test_redis_client.py`.
- Observable behavior: WARNING lines `Circuit breaker closed -> open` (and back) appear in app logs exactly on state changes — verify by stopping redis, exercising nothing (no runtime ops exist yet), and confirming no spam in logs.

- [ ] **Step 4: Final commit (only if anything is uncommitted)**

```bash
git status --short
```

Expected: clean tree.

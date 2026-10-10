# Redis M1 — Infra & Client Wiring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the Redis service to compose, pin redis-py 8.x, create the lifespan-managed async Redis client module, and migrate `main.py` to a FastAPI lifespan — with no endpoint or behavior changes.

**Architecture:** Redis enters as a third backing service next to Postgres and MinIO. A single `app/core/redis.py` module owns the client lifecycle (init in lifespan, explicit `aclose()` on shutdown); nothing else touches Redis in M1. The startup hook migrates from deprecated `@app.on_event` to a lifespan context manager because the Redis pool requires explicit teardown.

**Tech Stack:** redis-py `redis.asyncio` (8.x), FastAPI lifespan, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-10-10-redis-rate-limit-cache-design.md` (§3, §7)
**Branch:** work continues on `feat/redis-cache-layer` (holds the spec commit). Later milestones get fresh branches after this merges to `dev`.

## Global Constraints

- Tests run **only inside Docker**: `docker compose exec app pytest`. Never run pytest locally.
- **After any test-suite run, restart the container** (`docker compose restart app`) before inspecting data or continuing development — the suite drops all DB tables.
- Python 3.12, FastAPI async, SQLAlchemy 2.0 async only — no sync sessions, no `print()` (use `logging.getLogger(__name__)`, matching existing modules).
- Dependency pin: `redis>=8,<9` (verified: taskiq-redis 1.2.4 requires `redis>=8.0.0,<9`; taskiq 0.13.0 requires `pydantic>=2.5,<3` — compatible with the project's `pydantic==2.7.0`).
- Config via env with defaults matching existing patterns (`S3_ENDPOINT` localhost default); never hardcode secrets.
- Rate-limit/breaker/cache behavior is **out of M1 scope** — M1 wires infrastructure only. No endpoint changes; Swagger output is unchanged.
- Redis boot behavior (decided): startup pings Redis, logs INFO on success / WARNING on failure, app boots either way.

---

### Task 1: Pin redis-py dependency

**Files:**
- Modify: `requirements.txt` (append one line)

**Interfaces:**
- Consumes: nothing
- Produces: `redis` (redis-py 8.x) importable inside the `app` container

- [ ] **Step 1: Add the dependency line**

Append to `requirements.txt`:

```
redis>=8,<9
```

- [ ] **Step 2: Rebuild the app image**

```bash
docker compose build app
```

Expected: build succeeds (native wheels for redis-py are pure Python + optional hiredis; no compiler needed since we pin the base package only).

- [ ] **Step 3: Verify the import inside the container**

```bash
docker compose run --rm app python -c "import redis; print(redis.__version__)"
```

Expected: prints `8.x.y` (8.x series).

- [ ] **Step 4: Commit**

```bash
git add requirements.txt
git commit -m "build: pin redis-py >=8,<9 (Taskiq-compatible)"
```

---

### Task 2: Redis settings fields + `.env.example`

**Files:**
- Modify: `app/core/config.py` (add 3 fields to `Settings`)
- Modify: `.env.example` (append Redis section)
- Test: `tests/test_config.py` (new file)

**Interfaces:**
- Consumes: existing `Settings` class in `app/core/config.py`
- Produces: `settings.REDIS_URL: str` (default `"redis://localhost:6379/0"`), `settings.REDIS_PASSWORD: str` (default `""`), `settings.REDIS_OP_TIMEOUT_MS: int` (default `50`) — Task 3 reads all three.

- [ ] **Step 1: Write the failing test**

Create `tests/test_config.py`:

```python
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
```

Note: required fields (`POSTGRES_USER`, `SECRET_KEY`, …) are satisfied by `tests/conftest.py`'s module-level `os.environ.setdefault` calls, which run for every test session.

- [ ] **Step 2: Run test to verify it fails**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: FAIL with `AttributeError`/pydantic error — `Settings` has no attribute `REDIS_URL` (field doesn't exist yet, pydantic ignores unknown attribute access → the assert raises `AttributeError`).

- [ ] **Step 3: Add the fields**

In `app/core/config.py`, inside `Settings` (after the object-storage block):

```python
    # Redis (rate limiting + cache; Taskiq arrives in a later milestone)
    REDIS_URL: str = Field("redis://localhost:6379/0", env="REDIS_URL")
    REDIS_PASSWORD: str = Field("", env="REDIS_PASSWORD")
    REDIS_OP_TIMEOUT_MS: int = Field(50, env="REDIS_OP_TIMEOUT_MS")
```

- [ ] **Step 4: Update `.env.example`**

Append:

```
# Redis (rate limiting + cache). REDIS_PASSWORD must match the compose
# redis service (it feeds --requirepass there and the URL's :password here).
REDIS_URL=redis://:redis_dev_pass@redis:6379/0
REDIS_PASSWORD=redis_dev_pass
REDIS_OP_TIMEOUT_MS=50
```

- [ ] **Step 5: Run test to verify it passes**

```bash
docker compose exec app pytest tests/test_config.py -v
```

Expected: PASS (1 test).

- [ ] **Step 6: Commit**

```bash
git add app/core/config.py .env.example tests/test_config.py
git commit -m "feat(config): REDIS_URL / REDIS_PASSWORD / REDIS_OP_TIMEOUT_MS settings"
```

---

### Task 3: `app/core/redis.py` — client lifecycle module

**Files:**
- Create: `app/core/redis.py`
- Test: `tests/test_redis_client.py` (new file)

**Interfaces:**
- Consumes: `settings.REDIS_URL`, `settings.REDIS_OP_TIMEOUT_MS` (Task 2)
- Produces (M2–M5 and the lifespan in Task 4 depend on these exact signatures):
  - `await init_redis() -> redis.asyncio.Redis` — idempotent; builds the pool on first call
  - `get_redis() -> redis.asyncio.Redis` — raises `RuntimeError` if not initialized
  - `await close_redis() -> None` — closes the pool, resets to uninitialized
  - Pool config: `decode_responses=True`, `socket_timeout` and `socket_connect_timeout` = `REDIS_OP_TIMEOUT_MS / 1000`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_redis_client.py`:

```python
"""Unit tests for the Redis client lifecycle. No live Redis needed —
redis.asyncio.Redis is lazy and does not connect on instantiation."""
import pytest

import app.core.redis as redis_module
from app.core.config import settings


@pytest.fixture(autouse=True)
def fresh_client():
    """Start and end every test uninitialized, regardless of test order."""
    redis_module._client = None
    yield
    redis_module._client = None


def test_get_redis_before_init_raises():
    with pytest.raises(RuntimeError):
        redis_module.get_redis()


@pytest.mark.asyncio
async def test_init_redis_configures_pool():
    client = await redis_module.init_redis()
    kwargs = client.connection_pool.connection_kwargs
    expected_timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
    assert kwargs["socket_timeout"] == pytest.approx(expected_timeout)
    assert kwargs["socket_connect_timeout"] == pytest.approx(expected_timeout)
    assert kwargs["decode_responses"] is True


@pytest.mark.asyncio
async def test_init_redis_is_idempotent():
    c1 = await redis_module.init_redis()
    c2 = await redis_module.init_redis()
    assert c1 is c2


@pytest.mark.asyncio
async def test_close_redis_resets_state():
    await redis_module.init_redis()
    await redis_module.close_redis()
    with pytest.raises(RuntimeError):
        redis_module.get_redis()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_redis_client.py -v
```

Expected: FAIL/ERROR with `ModuleNotFoundError: No module named 'app.core.redis'`.

- [ ] **Step 3: Write the module**

Create `app/core/redis.py`:

```python
"""Async Redis client lifecycle, managed by the FastAPI lifespan.

The pool is built lazily by ``init_redis()`` (called in the app lifespan)
and torn down explicitly by ``close_redis()`` — redis.asyncio has no
destructor magic, so skipping the explicit close leaks connections.
"""
import logging

import redis.asyncio as redis

from app.core.config import settings

logger = logging.getLogger(__name__)

_client: redis.Redis | None = None


async def init_redis() -> redis.Redis:
    """Create the shared client on an explicit pool (idempotent)."""
    global _client
    if _client is None:
        timeout = settings.REDIS_OP_TIMEOUT_MS / 1000
        pool = redis.ConnectionPool.from_url(
            settings.REDIS_URL,
            socket_timeout=timeout,
            socket_connect_timeout=timeout,
            decode_responses=True,
        )
        _client = redis.Redis(connection_pool=pool)
    return _client


def get_redis() -> redis.Redis:
    """Return the initialized client; callers must not close it."""
    if _client is None:
        raise RuntimeError(
            "Redis client not initialized; call init_redis() in the app lifespan"
        )
    return _client


async def close_redis() -> None:
    """Close the pool and reset to uninitialized (lifespan shutdown)."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_redis_client.py -v
```

Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add app/core/redis.py tests/test_redis_client.py
git commit -m "feat(core): lifespan-managed async Redis client module"
```

---

### Task 4: Lifespan migration in `main.py`

**Files:**
- Modify: `app/main.py` (replace `@app.on_event("startup")` block, lines 35–44, with a lifespan; adjust imports and the `FastAPI(...)` constructor)

**Interfaces:**
- Consumes: `init_redis()`, `close_redis()` from `app/core/redis` (Task 3)
- Produces: app with a lifespan that initializes and closes the Redis pool. Test fixtures using `httpx.AsyncClient(app=app)` do **not** execute lifespans, so the existing suite is unaffected.

- [ ] **Step 1: Rewrite the startup hook as a lifespan**

In `app/main.py`:

Add imports (top of file, alongside existing ones):

```python
from contextlib import asynccontextmanager
from app.core.redis import init_redis, close_redis
```

Replace the `@app.on_event("startup")` block with:

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Configure logging, create tables, sweep stale staging files, open Redis."""
    configure_logging(debug=settings.DEBUG)
    # Create tables if they don't exist (for dev; in prod use Alembic)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Remove temp files orphaned by hard kills (SIGKILL/OOM) — safe at startup
    # because nothing is in flight yet.
    storage.sweep_staging_dir()
    # Redis is best-effort at boot: log the outcome, never block startup
    # (the circuit breaker added in M2 formalizes degraded operation).
    client = await init_redis()
    try:
        await client.ping()
        logger.info("Redis connected at startup")
    except Exception as e:  # noqa: BLE001 — any connect/classified error counts
        logger.warning(f"Redis unreachable at startup, continuing without it: {e}")
    yield
    await close_redis()
```

Update the constructor (line 19–23):

```python
app = FastAPI(
    title="ASR Service Management System",
    description="A web-based system for managing speech-to-text requests.",
    version="0.1.0",
    lifespan=lifespan,
)
```

- [ ] **Step 2: Run the existing suite to verify no regression**

```bash
docker compose exec app pytest -v
```

Expected: all previously passing tests pass. The `client` fixture (`httpx.AsyncClient(app=app)`) never executes the lifespan, so Redis is never touched by tests.

- [ ] **Step 3: Restart the container (mandatory after a suite run)**

```bash
docker compose restart app
```

- [ ] **Step 4: Commit**

```bash
git add app/main.py
git commit -m "refactor(main): migrate on_event startup to lifespan; init/close Redis"
```

---

### Task 5: Compose `redis` service + app wiring

**Files:**
- Modify: `docker-compose.yml` (new `redis` service; `app` gains `depends_on` entry and `REDIS_URL` env)

**Interfaces:**
- Consumes: `REDIS_URL` (Task 2), lifespan init (Task 4)
- Produces: `redis` reachable at `redis://:redis_dev_pass@redis:6379/0` from the app container

- [ ] **Step 1: Add the redis service**

In `docker-compose.yml`, insert after the `db` service:

```yaml
  redis:
    image: redis:8-alpine
    container_name: asr_redis
    restart: unless-stopped
    command: ["redis-server", "--save", "", "--appendonly", "no", "--maxmemory", "256mb", "--maxmemory-policy", "allkeys-lru", "--requirepass", "${REDIS_PASSWORD:-redis_dev_pass}"]
    healthcheck:
      test: ["CMD-SHELL", "redis-cli -a ${REDIS_PASSWORD:-redis_dev_pass} ping | grep PONG"]
      interval: 10s
      timeout: 5s
      retries: 5
```

(`redis-cli -a` prints a security warning to its own stderr on every healthcheck run — harmless in compose logs; no host port is published on purpose.)

- [ ] **Step 2: Wire the app service**

In the `app` service, add to `depends_on`:

```yaml
      redis:
        condition: service_healthy
```

Add to `environment`:

```yaml
      - REDIS_URL=redis://:${REDIS_PASSWORD:-redis_dev_pass}@redis:6379/0
```

- [ ] **Step 3: Verify end to end**

```bash
docker compose up -d
docker compose ps
docker compose logs app 2>&1 | grep -i redis
```

Expected: `asr_redis` shows `healthy`; app log contains `Redis connected at startup`; `/health` still returns ok.

Negative check (Redis down does not block boot):

```bash
docker compose stop redis
docker compose restart app
docker compose logs app 2>&1 | grep -i "unreachable"
docker compose start redis
```

Expected: WARNING `Redis unreachable at startup, continuing without it`, app still serving `/health`. Start redis again afterwards.

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "feat(compose): redis service (cache-only, allkeys-lru) wired into app"
```

---

### Task 6: Full-suite verification & DoD check

**Files:** none (verification only)

- [ ] **Step 1: Run the complete suite**

```bash
docker compose exec app pytest -v
```

Expected: all tests pass, including the 5 new ones (1 config + 4 redis client).

- [ ] **Step 2: Restart the container (mandatory after a suite run — the suite drops tables)**

```bash
docker compose restart app
```

The lifespan's `create_all` recreates the tables on boot.

- [ ] **Step 3: DoD checklist**

- `docker compose up` from clean clone works: confirmed in Task 5 Step 3.
- Tests pass in Docker: confirmed above.
- Swagger unchanged: M1 adds no endpoints — spot-check `/docs` renders and shows no new/changed operations.
- No unrelated files touched: `git diff --stat dev` should show only `requirements.txt`, `app/core/config.py`, `app/core/redis.py` (new), `app/main.py`, `docker-compose.yml`, `.env.example`, `tests/test_config.py` (new), `tests/test_redis_client.py` (new), plus the spec doc from before this plan.

- [ ] **Step 4: Final commit (only if anything is uncommitted)**

```bash
git status --short
```

Expected: clean tree. If anything is dirty, commit it with a scoped message before declaring M1 done.

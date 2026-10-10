# Design: Redis Rate-Limiting + Cache Layer

**Date:** 2026-10-10
**Status:** Approved (design reviewed in session; see Milestones for execution order)
**Scope decision:** Rate limiting was previously listed as out of scope in `CLAUDE.md` and `docs/CONTEXT.md`. This design is the spec update that pulls it into scope. Both docs are updated as part of this work (M6).
**Predecessor research:** `docs/research/2026-09-27-redis-feasibility.md` — mechanism facts, delivery semantics, and library constraints cited below come from that document.

---

## 1. Problem and goals

The ASR service is a single `app` process with no middleware, no cache, and no request throttling. Every authenticated request hits Postgres for the user row; every endpoint accepts unlimited traffic; the mock-ASR pipeline has no protection against a client flooding submissions.

This milestone adds **Redis** (via `redis-py` async client) for two uses, and nothing more:

1. **Rate limiting** — tiered fixed-window limits on `/api/v1` endpoints.
2. **Cache layer** — cache-aside on the auth dependency's user-by-id lookup.

Taskiq is **explicitly deferred** to a follow-up milestone. The dependency choice is verified Taskiq-compatible so the later migration has no version conflict (see §2).

## 2. Dependency decision

| Package | Version | Why |
|---|---|---|
| `redis` (redis-py) | `>=8,<9` | `redis.asyncio` is the official async client. Verified against future stack: taskiq-redis 1.2.4 pins `redis>=8.0.0,<9`; taskiq 0.13.0 wants `pydantic>=2.5,<3` (project pins 2.7.0). Installing 8.x now is a strict subset of what Taskiq needs — no later conflict (unlike arq, which caps `redis<6`). |

No task queue library is installed in this milestone.

## 3. Architecture

Two new moving parts; nothing else restructured.

### 3.1 Compose: `redis` service

```yaml
redis:
  image: redis:8-alpine        # license note: Redis 8 is RSALv2/SSPL/AGPLv3
  container_name: asr_redis
  restart: unless-stopped
  command: ["redis-server", "--save", "", "--appendonly", "no", "--maxmemory", "256mb", "--maxmemory-policy", "allkeys-lru", "--requirepass", "${REDIS_PASSWORD}"]
  healthcheck:
    test: ["CMD", "redis-cli", "-a", "${REDIS_PASSWORD}", "ping"]
    interval: 10s
    timeout: 5s
    retries: 5
```

- **No persistence**: Redis holds only cache entries and rate counters — both reconstructible; Postgres remains the source of truth. (Research doc §4.2: "No persistence… sometimes used when caching.")
- **`allkeys-lru`**: evicting a rate counter resets one window; evicting a cache entry is a normal miss. `noeviction` is unnecessary because nothing in Redis here is unreconstructible.
- **No host port published**: only the compose network talks to it (unlike Postgres/MinIO, nothing on the host needs it; `docker compose exec asr_redis redis-cli` covers debugging).
- `app` gains `depends_on: redis: {condition: service_healthy}` and `REDIS_URL` / `REDIS_PASSWORD` env entries.

### 3.2 New application modules

| Module | Responsibility |
|---|---|
| `app/core/redis.py` | Lifespan-managed `redis.asyncio.Redis` on an explicit `ConnectionPool`; 50ms op timeout; wrapped by the circuit breaker; `await client.aclose()` on shutdown. |
| `app/services/rate_limiter.py` | Fixed-window limiter (Redis path + in-process fallback path). |
| `app/services/cache.py` | Cache-aside helper for user-by-id. |
| `app/api/deps.py` | Gains a `rate_limit(tier)` dependency factory. |

### 3.3 `app/main.py` lifespan migration

`@app.on_event("startup")` is migrated to a FastAPI **lifespan** context manager in the same milestone. This is required, not cosmetic: the Redis pool needs explicit teardown (`aclose()`), and `on_event` is already flagged as deprecated in `docs/CONTEXT.md`. Existing startup work (logging, `create_all`, staging sweep) moves into the lifespan unchanged.

## 4. Rate limiting

### 4.1 Enforcement point

A `rate_limit(tier)` FastAPI dependency applied per-route on `/api/v1` routes. The auth dependency runs first, so `user_id` is available for keying on authenticated routes. Routes stay thin; no middleware is introduced (middleware would need to re-parse the JWT to know the user).

**Scope:** `/api/v1` routes only. Template pages, `/static`, and `/health` are not rate-limited.

### 4.2 Keys

```
rl:{tier}:{identity}:{window_start_epoch}
```

- `identity` = `user_id` when authenticated; client IP (`request.client.host`) otherwise. Auth endpoints run pre-auth, so they key on IP. `X-Forwarded-For` is **not** trusted — there is no reverse proxy (out of scope per standing decision).

### 4.3 Algorithm: fixed window

60-second windows. One small Lua script (`EVAL`) performs `INCR` + `EXPIRE`-on-first-hit atomically — the documented pattern from the research doc §3.5 (naive `INCR`-then-`EXPIRE` races crash between the two commands and can leave a permanent key).

Boundary-burst caveat (up to 2× limit across a window boundary) is accepted: these limits are defense-in-depth for a single-node project, not billing quotas. Chosen over sliding-window/token-bucket because the fixed-window counter maps 1:1 onto the in-process fallback limiter, so degraded mode behaves identically.

### 4.4 Tiers

| Tier | Endpoints | Default limit | Key |
|---|---|---|---|
| `auth` | `POST /auth/login`, `POST /auth/register` | 5/min | client IP |
| `heavy` | upload, submit, retry | 10/min | user |
| `read` | list, get, statuses, download | 120/min | user |

The read tier clears the dashboard's 3s polling (20 req/min/user) with headroom. All values are config, tunable without code changes.

### 4.5 Responses

- Every rate-limited response carries `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` (epoch of window end).
- Over limit: **429** with `Retry-After` (seconds to window end) and body `{"detail": "Rate limit exceeded"}`. Swagger shows the 429 response on limited endpoints.

## 5. Circuit breaker & degraded mode

One breaker, shared by the Redis client (it is a property of the connection, not of any endpoint).

- **Trip condition:** 3 consecutive **connection-class** failures (`redis.exceptions.ConnectionError` / `TimeoutError`). Command errors (e.g. `WRONGTYPE`) do not trip it.
- **Timeout:** 50ms per Redis op (`socket_timeout` + `socket_connect_timeout`). The 20ms lower bound of the reviewed 20–50ms range stays available as a config knob.
- **States:** `closed` → (3 consecutive failures) → `open` (15s) → `half-open` (single probe) → success closes / failure reopens.
- **Open mode behavior:**
  - Rate limiter falls back to an in-process `OrderedDict` LRU (cap 10,000 identities) running the **same** fixed-window logic and limits.
  - Cache helper becomes a no-op: reads return miss, writes skip.
  - Rate-limited responses add `X-RateLimit-Degraded: true`.
  - One WARNING log per state change (not per request).
- **Boot:** Redis unreachable at startup does not block app startup — the pool is lazy and the breaker opens on first failure. `depends_on: service_healthy` handles ordering; a later Redis crash is handled by the breaker.
- **Accuracy note:** the app is a single process, so the in-process fallback limiter is *accurate*, not approximate. Caveats recorded in docs: counters are lost on restart and not shared if the app is ever scaled to multiple replicas.

## 6. Cache layer

Cache-aside on **one thing only**: the auth dependency's user-by-id lookup.

- Key: `user:{id}` — JSON body of the user record, TTL 300s (`USER_CACHE_TTL_SECONDS`).
- On miss: DB lookup, then set. On hit: no Postgres round-trip.
- Invalidation: explicit `delete` on the password-change write path (the single mutation path for user records).
- Request/statuses data is **not** cached — it changes on every status transition made by the very background task being watched; caching it is a correctness surface, not a performance win (research doc §3.4).

## 7. Configuration

New `Settings` fields (all via env, `.env.example` updated):

```
REDIS_URL                      # redis://:pass@redis:6379/0
REDIS_PASSWORD                 # must match the compose requirepass
RATE_LIMIT_AUTH_PER_MIN=5
RATE_LIMIT_HEAVY_PER_MIN=10
RATE_LIMIT_READ_PER_MIN=120
RATE_LIMIT_WINDOW_SECONDS=60
REDIS_OP_TIMEOUT_MS=50
BREAKER_FAILURE_THRESHOLD=3
BREAKER_COOLDOWN_SECONDS=15
USER_CACHE_TTL_SECONDS=300
```

## 8. Testing (Docker-only)

All tests run inside the container per `CLAUDE.md`; the container is restarted after every suite run (the suite drops tables).

- **Unit:**
  - Fixed-window math with a fake clock (window rollover, remaining/reset computation).
  - Fallback limiter parity with the Redis path (same limits, same window semantics).
  - Breaker state machine against a fake Redis (trip threshold, cooldown, half-open single probe, command errors don't trip).
  - Cache helper hit/miss/invalidation.
- **Integration** (`httpx.AsyncClient`):
  - 6th login within a minute → 429 + `Retry-After`; standard headers on all limited routes.
  - Degraded mode forced deterministically by pointing `REDIS_URL` at a dead port → fallback limiter still enforces counts, `X-RateLimit-Degraded: true` present.
  - Cached user lookup does not re-hit Postgres (query counting); password change invalidates.
- Coverage target per CLAUDE.md: >80% on new `app/services/` code.
- Mocked-ASR transcription flow is untouched and its tests unaffected.

## 9. Milestones

Branch: one feature branch per milestone (e.g. `feat/redis-infra`, `feat/redis-breaker`), merged to `dev` after review. Baseline DoD per milestone: runs cleanly via `docker compose up` from clean clone, tests pass in Docker, Swagger reflects any endpoint changes, no unrelated files touched.

| # | Milestone | Contents | Verify |
|---|---|---|---|
| **M1** | Redis infra & client wiring | compose `redis` service; `redis>=8,<9` pin; `app/core/redis.py` (pool + client + 50ms timeout); `main.py` lifespan migration; config fields; `.env.example` | `docker compose up` → redis healthy, app connects (INFO log); existing suite passes unchanged |
| **M2** | Circuit breaker | breaker wrapping the Redis client; state machine; WARNING logs on transitions; hooks exposed for limiter/cache | unit tests: trip/cooldown/half-open/command-error-doesn't-trip; integration: dead-redis URL → degraded behavior |
| **M3** | Rate limiter (Redis path) | `rate_limit(tier)` dependency; tier table; Lua fixed window; headers; 429 + `Retry-After`; Swagger 429s | integration: auth limit trips at 6th login; headers present on all limited routes |
| **M4** | Fallback limiter | in-process fixed-window LRU fallback; `X-RateLimit-Degraded: true` | integration: dead-redis → counts still enforced locally, header present; unit: parity with Redis path |
| **M5** | User cache | `cache.py`; auth-dependency cache-aside; invalidation on password change | unit: hit/miss/invalidation; integration: no second DB hit within TTL; password change busts cache |
| **M6** | Docs & wrap-up | `CLAUDE.md` (rate limiting in scope, Redis in stack); `docs/CONTEXT.md` Redis section with decision date; coverage check | DoD checklist; >80% coverage on new services code |

M1 → M2 → M3 → M4 → M5 → M6 in order; each is independently mergeable and leaves the tree green.

## 10. Explicitly out of this milestone

- Taskiq / broker choice / worker container (next milestone; `RedisStreamBroker` is the predetermined candidate per the feasibility doc).
- Caching of request/status data.
- Distributed locks, pub/sub, `X-Forwarded-For`/proxy logic, CSP, HTTPS.
- Any change to the polling mechanism or the transcription flow.

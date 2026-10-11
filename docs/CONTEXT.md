# Project Context — ASR Service Management System

Session-wide standing invariants live in `CLAUDE.md`. This file holds situational, milestone-specific, and occasionally-needed details consolidated from the original `docs/raw/` (now archived under git history). Sources: condensed from 17 raw docs (see `docs/CONTEXT.md` provenance below).

> **Stale-pointer fix:** `CLAUDE.md` historically referenced `docs/spec.md` for the full requirements doc, but that file did not exist in the repo. The spec was consolidated into this file and `CLAUDE.md` now points here.

---

## Provenance & conflict log

This file consolidates 17 condensed docs (condensed via the `doc-summary` skill). Known discrepancies across sources, resolved by preferring the most-implemented / latest state:

| # | Conflict | Resolution |
|---|----------|------------|
| 1 | Auth transport: `overall_issues.md` uses cookie auth (`access_token` httponly, samesite=lax); `planning.md` uses Bearer header | **Both coexist.** API accepts Bearer header *and* cookie (`deps.py`: `token = token or request.cookies.get("access_token")`). Documented in [Auth matrix](#auth-matrix). |
| 2 | `stored_filename` on `TranscriptionRequest` vs `@computed_field` | **Current = removed from `TranscriptionRequest`; exposed via `@computed_field` from `AudioFile.blob.stored_filename`** (audio-blob-dedup plan task 3/5). |
| 3 | Retry in-place vs new request | **Current = new request** via `submit_transcription_request()` returning 201. In-place badge-update description in `frontend-test-issues.md` is superseded. |
| 4 | Cookie vs Bearer | Same as #1. `is_authenticated` helper (`deps.py:17-26`) distinguishes template (None→redirect) vs API (401 JSON). API `get_current_user` left untouched (still 401 JSON). |
| 5 | Logging style | `CLAUDE.md` originally said "standard `logging` module"; `planning.md`/commit say "structured JSON logging". **Resolved:** `app/core/logging.py` uses `loguru`. |
| 6 | `GET /favicon.ico` | Listed as open/NOT-FIXED in `frontend-test-issues.md` and `overall_issues.md`; listed as COMPLETE (Task 7/13) in `frontend-test-issues_v2.md`. **Status ambiguous — see [Known issues](#known-issues).** |
| 7 | Test counts | `overall_issues.md` = 103 pass; `frontend-test-issues.md` = 69; `frontend-test-issues_v2.md` = 106. Reflects chronological growth (Milestone 2 → 3/4 → Task 10). |

---

## Milestone roadmap (M0–M5)

| Milestone | Scope | Key deliverables | Status |
|-----------|-------|------------------|--------|
| M0 | Scaffold | Dockerfile, compose (db+app), `.env.example`, requirements, alembic async setup, `GET /health`, `test_health.py` | Done |
| M1 | User Auth (JWT) + Repository layer | `users` table (UUID PK, unique email, bcrypt `hashed_password`, `created_at`); `/register` `/login` `/me`; JWT security; frontend auth templates + localStorage | Done |
| M2 | File upload | `audio_files`; `POST /upload`, `GET /files`, `/files/{id}/download`; drag-drop + progress UI; wavesurfer modal; 25MB cap, SHA256 dedup | Done |
| M3 | Request submission + ASR integration | `transcription_requests` (status ENUM, FK audio_files, result_text, error_message); `POST /requests`, `GET /requests`, `GET /requests/{id}`; `asr_client.py` (httpx, retry, 30s timeout) | Done |
| M4 | Dashboard search/filter/playback | `dashboard.html` (2 tables, wavesurfer, search/filter/pagination, retry, transcript modal); `POST /requests/{id}/retry`; `PaginatedAudioFiles`/`PaginatedTranscriptionRequests` | Done |
| M5 | Structured logging + export + OpenAPI | TXT download (`GET /requests/{id}/download`); `app/core/logging.py` (JSON loguru); global exception handlers; OpenAPI polish | Done |

### M5 deliverables (from spec/planning)
Source code, Docker Compose configuration, README, Documentation, Database migrations, Seed data (`python -m app.db.seed`), Demo video.

---

## Tech stack (recap; see CLAUDE.md for standing rules)

- Python 3.12, FastAPI (async), SQLAlchemy 2.0 async ORM + asyncpg, Alembic, PostgreSQL 15
- JWT access tokens (no refresh). bcrypt for passwords.
- Jinja2 + Bootstrap 5 + vanilla ES6 JS (no frontend framework)
- httpx (async) for ASR service calls
- loguru for structured JSON logging
- Redis (redis-py async) — rate limiting + user cache (decision 2026-10-10; see the Redis rate-limit + cache layer section below)
- wavesurfer.js (vendored at `static/js/wavesurfer.min.js` — do not re-vendor)
- Docker Compose; pytest + httpx.AsyncClient

---

## Database schema (current)

### `users`
`id` (UUID PK, `uuid_generate_v4()`), `email` (String, unique, indexed), `hashed_password` (String, not null), `is_active` (Boolean, default True), `created_at` (DateTime, timezone, server_default).

### `audio_blobs` (content-addressable storage)
`sha256_checksum` (PK = content address), `stored_filename`, `file_path`, `file_size`, `mime_type`. PostgreSQL `ON CONFLICT DO NOTHING` for dedup. Cross-user identical uploads share 1 blob.

### `audio_files`
Per-user records. `blob_checksum` (FK to `audio_blobs.sha256_checksum`). Physical files written once to `./uploads/<user_id>/<uuid>.<ext>`, shared across users uploading identical bytes. `AudioFileRead` exposes blob fields via `@computed_field` so the frontend is unchanged.

### `transcription_requests`
`id` (UUID PK), `user_id` (FK), `audio_file_id` (FK), `status` (ENUM `pending|processing|completed|failed`, named `requeststatus`), `created_at`/`updated_at` (TZ, server_default `now()`), `completed_at` (TZ, nullable), `result_text` (Text), `error_message` (Text), `stored_filename` (VARCHAR). **No denormalized file fields beyond `stored_filename`.** Live HTTP results: cross-user identical upload → 1 blob + 2 file rows; download → 200 `audio/mpeg`; TXT → 200 `text/plain` ("hello world").

### Status transitions
`pending → processing → completed | failed`. Terminal states (completed/failed) are immutable.

### Repositories
- `UserRepository`: `create`, `get`, `get_by_email`, `get_by_id`
- `AudioFileRepository`: `create` (takes `blob_checksum`), `get`, `get_by_id` (uses `joinedload(AudioFile.blob)`), `get_by_user(search, page, size) -> (List[AudioFile], total)`
- `TranscriptionRequestRepository`: `get`, `get_by_user`, `get_by_id_and_user`, `get_by_audio_file`, `create`, `update_status`, `update_result`, `update_error`
- `AudioBlobRepository`: `get_or_create`, `get`, `get_reference_count`, `delete`

---

## API endpoints (base `/api/v1/`)

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| `GET` | `/health` | None | Health check |
| `POST` | `/auth/register` | None | `Array.isArray(err.detail)?...err.detail.map(e=>e.msg).join(', '):(err.detail\|'Login failed')` |
| `POST` | `/auth/login` | None | `name="username"` (was `name="email"`); JWT Bearer + cookie |
| `GET` | `/auth/me` | JWT | |
| `PUT` | `/auth/password` | JWT | `{"current_password", "new_password" (min 8)}`; verifies against a fresh DB row (never the possibly cached auth user); 200 `{"detail": "Password updated"}`, 400 `Incorrect password`, 422 short password, heavy-tier 429 |
| `GET` | `/uploads/files` | JWT | `search`, `page`(def 1), `size`(def 10, max 100) → `{items,total,page,size,pages}` |
| `POST` | `/uploads/upload` | JWT | 25MB, audio MIME+ext |
| `GET` | `/uploads/files/{file_id}/download` | JWT | `FileResponse`, `Content-Type`/`Content-Disposition` from metadata |
| `POST` | `/requests/` | JWT | body `{"audio_file_id":"<uuid>"}` (Body embed); 201 + `TranscriptionRequestRead` |
| `GET` | `/requests/{request_id}` | JWT | 200 + `TranscriptionRequestRead` |
| `GET` | `/requests` | JWT | `search`(stored_filename/result_text), `status`, `audio_file_id`, `page`, `size` → paginated |
| `POST` | `/requests/{request_id}/retry` | JWT | 201 + new request; 400 if not failed/completed |
| `GET` | `/requests/{request_id}/download` | JWT | `PlainTextResponse`, `Content-Type: text/plain`, `Content-Disposition: attachment; filename="transcription-{request_id[:8]}.txt"`; 400 not completed, 404 not found, 401 unauth |
| `GET` | `/requests/statuses` | JWT | Polling support: returns `[{id, status}]` for the current `search`/`status`/`page`/`size` view. Sends `ETag` + `Cache-Control: no-store`; returns empty `304` when `If-None-Match` matches. **Must be declared above `/{request_id}`** — Starlette matches in declaration order. |

**Route note:** `POST /requests/` (201) is distinct from `POST /requests/{request_id}/retry` — different path segment counts; route order does not matter.

> **Rate limits:** every `/api/v1` route is rate-limited (fixed window, 60s) — see the Redis rate-limit + cache layer section. Over limit: 429 `{"detail": "Rate limit exceeded"}` + `Retry-After`. Auth-tier endpoints key on client IP; heavy/read tiers key on user id.

> **Single-segment routes under `/api/v1/requests/` must be declared above `@router.get("/{request_id}")`.** Verified empirically: `GET /api/v1/requests/statuses` is fully captured by the catch-all when declared after it, and returns 404 rather than an error — `uuid.UUID("statuses")` raises `ValueError` into a `return None` in `get_by_id_and_user`. This affects any future single-segment route, not just `/statuses`.

### Frontend routes (templates)
`/` (index), `/login`, `/register`, `/logout` (303 redirect to `/login` — JWT not revocable), `/dashboard` (Jinja2, `templates/dashboard.html`).

`ASR_SERVICE_URL` in `.env` must NOT include `/transcribe` (client/ASR client appends it): `http://asr-service:8000`.

---

## Auth matrix

| Context | Mechanism | Failure |
|---------|-----------|---------|
| API endpoints | Bearer header via `OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)` reading `Authorization` header + `access_token` cookie | 401 JSON |
| Template routes (`deps.py`) | `get_current_user_for_template` (returns None) | 303 redirect to `/login` |
| Login UX | `name="username"`; error: `Array.isArray(err.detail)?err.detail.map(e=>e.msg).join(', '):(err.detail||'Login failed')` | client-side alert is **replaced** by `window.location.href` redirect (Task 4) |
| `is_authenticated` | `@property` on `User` (template check) | — |
| `authHeaders()` | returns `{}` when no token | — |
| JWT | HS256, `data={"sub": str(user.id)}` | configurable expiration |

---

## Frontend conventions (current)

- `templates/dashboard.html`: two tables — "My Files" (Filename, Uploaded, Size, Actions) and "My Requests" (Status badge, Stored Filename, Requested, Result, Actions).
- Audio modal (`#audioModal`): **file rows only** — request rows have no Play buttons. Blob via `XMLHttpRequest` + `Bearer` token → `URL.createObjectURL()` → wavesurfer; `URL.revokeObjectURL()` on close.
- Transcript modal (`#transcriptModal`): textarea + Export TXT in row button and modal footer (both call `GET /requests/{id}/download`).
- Status badges: `pending`→`bg-secondary`, `processing`→`bg-info`, `completed`→`bg-success`, `failed`→`bg-danger`.
- Retry: `POST /requests/{id}/retry`; optimistic badge→`pending` (no confirmation dialog), toast "Retry submitted!".
- Polling: `setInterval` 3s (only when pending/processing rows exist); pauses on `visibilitychange` when tab hidden.
- `submitTranscriptionRequest(fileId)`: POST `/requests/` with `{"audio_file_id": fileId}`, Bearer header; spinner (`spinner-border spinner-border-sm`) + disabled while submitting; button order Play → Submit Transcription → Download (all outline `btn-outline-success`).
- Upload validation: extension-first (`.mp3`, `.wav`, `.m4a`, `.ogg`, `.flac`, case-insensitive); MIME `audio/*` OR `None` OR `application/octet-stream` accepted if ext valid (`storage.py:63-83`); `text/plain` → 400.
- ASR retry (exponential backoff): `max_retries=2`, `base_delay=1s`, delays 1s→2s (`base_delay * (2**attempt)`); retries on `httpx.RequestError`/`TimeoutException`/5xx, NOT on 4xx (`asr_client.py:30-78`).
- Static assets: `app.mount("/static", StaticFiles(directory="static"), name="static")` in `app/main.py`.
- `wavesurfer.min.js` in `<head>` of `base.html` (after Bootstrap CSS).

---

## Redis rate-limit + cache layer (decision 2026-10-10)

Spec: `docs/superpowers/specs/2026-10-10-redis-rate-limit-cache-design.md` (approved 2026-10-10). This decision pulled rate limiting into scope; the out-of-scope list at the bottom of this file was updated accordingly. Milestones (spec §9): Redis M1 infra → M2 breaker → M3 rate limiter → M4 fallback limiter → M5 user cache → M6 docs/wrap-up, one branch each, merged to `dev` after review. Taskiq / task queue is explicitly deferred to a follow-up milestone.

### Infrastructure
- Compose service `redis`: image `redis:8-alpine`, `container_name: asr_redis`, no persistence (`--save ""`, `--appendonly no`), `maxmemory 256mb`, `maxmemory-policy allkeys-lru`, `--requirepass ${REDIS_PASSWORD}`. Healthcheck: `redis-cli -a ... ping`. No host port published — compose network only; debug via `docker compose exec asr_redis redis-cli -a $REDIS_PASSWORD`.
- `app` `depends_on: redis: {condition: service_healthy}`; config via `REDIS_URL` / `REDIS_PASSWORD`.

### Modules
| Module | Responsibility |
|---|---|
| `app/core/redis.py` | Lifespan-managed `redis.asyncio.Redis` on an explicit `ConnectionPool`; 50ms op timeout (`REDIS_OP_TIMEOUT_MS`); breaker-wrapped `execute_redis(op)`; `await client.aclose()` on shutdown; lazy init — Redis unreachable at startup logs a WARNING and never blocks startup. |
| `app/core/breaker.py` | Shared circuit breaker (a property of the connection, not of any endpoint): `closed` → 3 consecutive connection-class failures → `open` (15s) → `half-open` single probe → success closes / failure reopens. Command errors (e.g. `WRONGTYPE`) never trip it. One WARNING log per state change, not per request. |
| `app/services/rate_limiter.py` | Fixed-window limiter: Redis path is one Lua script (`EVAL`) doing `INCR` + `EXPIRE`-on-first-hit atomically; fallback path is an in-process `OrderedDict` LRU (cap 10,000 identities) with identical fixed-window semantics. |
| `app/services/cache.py` | Cache-aside helper for `user:{id}`; best-effort — any Redis failure (unreachable, breaker open, `RedisNotInitialized` subclassing `RedisUnavailable`) degrades to a miss on reads / silent skip on writes; can never make authentication fail. |

### Rate limiting
- Enforcement: `rate_limit(tier)` dependency applied per-route on `/api/v1` routes only. Template pages, `/static`, and `/health` are not rate-limited. The auth dependency runs first, so authenticated routes key on `user_id`.
- Key: `rl:{tier}:{identity}:{window_start_epoch}`. `identity` = `user_id` when authenticated, client IP (`request.client.host`) otherwise. `X-Forwarded-For` is not trusted (no reverse proxy).
- 60-second windows (`RATE_LIMIT_WINDOW_SECONDS`); fixed-window boundary burst (up to 2× limit across a boundary) is accepted — defense-in-depth for a single-node project, not billing quotas.
- Tiers: `auth` = `POST /auth/login`, `POST /auth/register`, 5/min, by IP · `heavy` = upload, submit, retry, password change, 10/min · `read` = list, get, statuses, download, 120/min (clears the 3s polling with headroom).
- Every limited response carries `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` (epoch of window end). Over limit: 429 with `Retry-After` (seconds to window end) and body `{"detail": "Rate limit exceeded"}`; Swagger documents the 429 on limited endpoints.
- Degraded mode (breaker open): fallback limiter enforces the same limits in-process (accurate for the single-process app; counters lost on restart, not shared across replicas) and responses add `X-RateLimit-Degraded: true`.

### User cache
- Key `user:{id}` holds the `UserRead` JSON body, TTL 300s (`USER_CACHE_TTL_SECONDS`). Cache-aside in **both** `get_current_user` and `get_current_user_for_template`: hit → `UserRead` from JSON, miss → DB lookup then write. No negative caching.
- Invalidation: explicit delete on the password-change write path (`PUT /auth/password` — the single mutation path for user records). Accepted race: a stale entry can survive ≤300s (single-node accepted caveat).
- Request/status data is never cached — it changes on every status transition made by the watched background task. Redis holds only reconstructible data; Postgres remains the source of truth.

### Config (env; see `.env.example`)
`REDIS_URL` · `REDIS_PASSWORD` · `RATE_LIMIT_AUTH_PER_MIN=5` · `RATE_LIMIT_HEAVY_PER_MIN=10` · `RATE_LIMIT_READ_PER_MIN=120` · `RATE_LIMIT_WINDOW_SECONDS=60` · `REDIS_OP_TIMEOUT_MS=50` · `BREAKER_FAILURE_THRESHOLD=3` · `BREAKER_COOLDOWN_SECONDS=15` · `USER_CACHE_TTL_SECONDS=300`

### Coverage gate (Redis feature, added in M6)
`pytest-cov` (in `requirements.txt` since M6); no committed pytest config. Gate command, in Docker only, **each of the four modules must be ≥80%**:

```bash
docker compose exec app pytest -q --cov=app.core.breaker --cov=app.core.redis --cov=app.services.rate_limiter --cov=app.services.cache --cov-report=term-missing --cov-fail-under=80
```

---

## Test conventions & config

- Run ONLY inside Docker: `docker compose exec app pytest` (or `docker compose run --rm app pytest`).
- After test suite: **restart the container** (suite drops all DB tables).
- Mock external ASR calls — `httpx.MockTransport` + `unittest.mock.AsyncMock`; no real HTTP.
- Test DB: `TEST_DATABASE_URL="postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"` (PostgreSQL, not SQLite — same as prod).
- Standardized fixtures: `async_engine` (function-scoped, creates/drops tables), `async_session`, `client` (dependency override).
- Transaction handling: non-upload tests `commit()` after each test (matching repo commit behavior); upload tests `rollback()` to avoid FS conflicts.
- Every user-dependent test creates a user via `UserRepository` first.
- Compare UUID objects to UUID objects (not strings); for negative tests use `"00000000-0000-0000-0000-000000000000"`.
- Target >80% coverage on `app/services/` and `app/db/`.
- Upload tests consolidated into `tests/test_uploads.py` (auth, oversized, invalid MIME, invalid ext, valid).
- Test `test_storage.py` (14 cases): None content_type, `application/octet-stream`, standard audio MIME, `text/plain` rejection, case-insensitivity, all 5 extensions × 3 MIME scenarios.
- TDD workflow: write failing test → verify fail → implement → verify pass → commit. Rollback on failure.

### Test file inventory
`test_health.py`, `test_user_repo.py`, `test_uploads.py`, `test_list_endpoint.py`, `test_audio_endpoint.py`, `test_audio_file_repo.py`, `test_transcription_request_repo.py`, `test_asr_client.py`, `test_request_service.py`, `test_request_submit.py`, `test_request_status.py`, `test_request_auth.py`, `test_request_filter_search.py`, `test_request_download.py`, `test_frontend_routes.py`, `test_blob_repo.py`, `test_upload_cross_user.py`, `test_storage.py`, `test_breaker.py`, `test_config.py`, `test_redis_client.py`, `test_rate_limiter.py`, `test_rate_limit.py`, `test_rate_limit_degraded.py`, `test_rate_limit_deps.py`, `test_auth_password.py`, `test_user_cache.py`, `test_user_cache_integration.py`.

---

## Known issues / open items

- **`GET /favicon.ico`** — status ambiguous. Listed as NOT FIXED (`overall_issues.md`) vs COMPLETE (Task 7/13 in `frontend-test-issues_v2.md`). `test_upload_cross_user.py` and live HTTP verified download returns 200 audio; the favicon route is **not confirmed**. Action: create `static/favicon.ico` + add `<link rel="icon" href="/static/favicon.ico">` to `<head>` of `base.html`. (Not yet verified in working tree.)
- **`showToast()` target** — `dashboard.html:169-171` writes into `#upload-result` (non-dedicated container). Action: route to a dedicated toast container. (NOT FIXED per `overall_issues.md`.)
- **ASR-down handling** — when ASR unreachable, retry request fails immediately; no circuit breaker. Action: add backoff in `app/services/request_service.py` or ASR client; optionally mark `pending` not `failed` when ASR unreachable. (Open item.)
- **Deprecation warnings** — `datetime.utcnow()`, `TemplateResponse` (Playwright test infra). No functional impact. (`on_event` resolved: `app/main.py` migrated to the FastAPI `lifespan` context manager in Redis M1 — the lifespan is also the Redis pool's teardown point.)

---

## Cookie auth (historical, preserved per Do-Not-Re-litigate)

`set_cookie(key="access_token", value=access_token, httponly=True, samesite="lax", max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES*60)`. Logout = `RedirectResponse` + `delete_cookie("access_token")`. This coexists with Bearer header auth (see Auth matrix).

---

## Out of scope (do not add speculatively)

CSP/security headers, HTTPS/reverse-proxy config, refresh tokens, WebSockets (use `setInterval` polling), frontend frameworks. (Rate limiting removed from this list on 2026-10-10 — now in scope via the Redis rate-limit + cache layer section.)

---

*Consolidated from 17 source docs on 2026-08-17. See git history for originals (`docs/raw/`).*

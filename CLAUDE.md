# CLAUDE.md for ASR Service Management System

Project-specific instructions for Claude Code. Covers standing decisions, conventions, and how to run things. Session-wide/situational details live in `docs/CONTEXT.md`.

## Stack

- Python 3.12, FastAPI (async), SQLAlchemy 2.0 async ORM (`AsyncSession`, asyncpg driver), Alembic, PostgreSQL 15
- JWT auth (access tokens only — no refresh tokens for this scope)
- Jinja2 + Bootstrap 5 + vanilla JS (ES6+, no frontend framework)
- httpx (async) for ASR service calls
- loguru for structured JSON logging (INFO/WARNING/ERROR)
- Docker Compose; pytest + httpx.AsyncClient for tests
- bcrypt password hashing

## Commands

```bash
# Run
docker compose up

# Migrations
alembic revision --autogenerate -m "message"
alembic upgrade head

# Tests (Docker only — never local)
docker compose exec <service_name> pytest   # or: docker compose run --rm <service_name> pytest
# After tests: restart the container (test suite drops all DB tables)

# Seed data
python -m app.db.seed
```

## Folder Structure

```
app/
  api/        # route definitions (thin routes)
  core/       # config, security, utilities
  db/         # SQLAlchemy models, session, repositories
  schemas/    # Pydantic models
  services/   # business logic (ASR integration, file processing)
```

- Repository pattern: data access in `app/db/`, business logic in `app/services/`, routes stay thin and call services.
- Dependency injection for DB sessions and services via FastAPI `Depends`.
- Errors surfaced with `HTTPException`; no bare exceptions leaking to routes.
- No `print()` statements — use `loguru` logging at INFO/WARNING/ERROR.
- Config via environment variables loaded with `python-dotenv`; never hardcode secrets.

## Architecture Decision: fully async

All DB access uses SQLAlchemy 2.0 async sessions (`AsyncSession`, `asyncpg` driver). Don't mix in sync sessions anywhere — the ASR calls and status auto-refresh depend on this being consistent end to end. Background transcription tasks create their own `AsyncSessionLocal` for isolation (do not share the request's session).

## Security (scoped to project size — don't add beyond this list)

- Password hashing: bcrypt.
- JWT access tokens (no refresh token flow).
- File upload validation: restrict to audio MIME types, cap file size.
- Secrets in `.env`, never in code.

Explicitly **out of scope** unless the internship spec is updated to require it: rate limiting, CSP/security headers, HTTPS/reverse-proxy config, refresh tokens. Don't add these speculatively.

## Testing

- Unit tests: services, repositories, utility functions.
- Integration tests: API endpoints via `httpx.AsyncClient`.
- Cover: auth flow, file upload, ASR integration (mock the external ASR call), status transitions.
- Target >80% coverage on `app/services/` and `app/db/`.
- Mock external ASR calls — never make real ASR HTTP requests in tests.
- **`Never run pytest on the local machine.** Python dependencies cannot be resolved locally — the project has native/OS-level deps that only exist inside the Docker image.
- Always run tests inside the project's Docker container: `docker compose exec <service_name> pytest` (or `docker compose run --rm <service_name> pytest`).
- **After running the test suite, restart the container before doing anything else.** The test suite drops all database tables as part of its logic, so the database is left empty/broken after a run. Restart before inspecting data, running the app manually, or continuing development.

## Docker

- `Dockerfile` for the backend service.
- `docker-compose.yml`: backend + Postgres 15, named volume for Postgres data, healthchecks on both services, restart policy `unless-stopped`.
- All config through `.env` (provide `.env.example` committed to the repo).
- **Subagent worktrees:** Before starting a new Docker stack, check if the main stack is already running (`docker compose ps` / `docker ps`). The worktree directory is a subdirectory of the repo root, and the main compose stack bind-mounts the repo root — so code changes made in a worktree are visible inside the already-running container. Use `docker compose exec <service_name> <cmd>` to run commands against it directly. Only start a separate stack if no stack is running, and use a unique `COMPOSE_PROJECT_NAME` to avoid container-name collisions (the compose file uses hardcoded `container_name` values like `asr_app`).

## Definition of Done (per milestone)

A milestone is complete only when:
1. It runs cleanly via `docker compose up` from a clean clone.
2. Relevant tests pass (`pytest`) — run inside Docker.
3. Swagger (`/docs`) reflects the new endpoints correctly.
4. No unrelated files were touched.

## Do Not Re-litigate (standing decisions)

- Repository pattern + thin routes + service layer separation.
- Async-first stack (`AsyncSession` + asyncpg) end to end; never mix sync sessions.
- JWT access tokens only — no refresh token flow; no cookie/session auth *as the primary* pattern (see docs/CONTEXT.md auth matrix for the Bearer+cookie nuance).
- No frontend frameworks — Bootstrap 5 + vanilla ES6 JS only.
- No WebSockets — `setInterval` polling only (3s interval when pending/processing rows exist; pause on hidden tab).
- Upload: 25 MB cap, audio-only MIME+extension validation, `application/octet-stream`/`None` accepted if extension is valid.
- Content-addressable audio storage: `audio_blobs` (PK `sha256_checksum`) + `audio_files` (FK `blob_checksum`); cross-user identical uploads share 1 blob. `@computed_field` exposes blob fields on `AudioFileRead` so the frontend is unchanged.
- `TranscriptionRequest` stores only `stored_filename` (copied at creation); all other file metadata resolves through the `AudioFile`/`AudioBlob` relationship. Do not re-add denormalized file fields.
- ASR integration: `POST {ASR_SERVICE_URL}/transcribe` (multipart, field `file`), response key `text`. `ASR_TIMEOUT_SECONDS` default 120. Retry: max 2, backoff 1s→2s, transient-only (connection errors/timeouts/5xx); no retry on 4xx.
- Status enum: `pending` → `processing` → `completed`|`failed` (terminal, immutable).
- Retry (`POST /requests/{id}/retry`): only for `failed`/`completed` requests; reuses `submit_transcription_request()` to create a **new** request (returns 201).
- File path: `./uploads/<user_id>/<uuid>.<ext>`.
- Out of scope: rate limiting, CSP, HTTPS/reverse-proxy, refresh tokens.

## General Working Guidelines

### 1. Think Before Coding
Don't assume, don't hide confusion, surface tradeoffs.
- State assumptions explicitly; if uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so.
- If something is unclear, stop and ask rather than guessing.

### 2. Simplicity First
Minimum code that solves the problem. Nothing speculative.
- No features beyond what's in `docs/CONTEXT.md` (the spec was consolidated there).
- No abstractions for single-use code.
- No configurability that wasn't requested.
- No error handling for impossible scenarios.
- If it could be a third of the length, rewrite it.

### 3. Surgical Changes
Touch only what you must.
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor working code.
- Match existing style even if you'd do it differently.
- Remove imports/variables only your change made unused; leave pre-existing dead code and just mention it.

### 4. Goal-Driven Execution
Every task gets explicit success criteria before you start:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
```
Use the Definition of Done above as the baseline verification for any milestone-level task.

---

*These guidelines are working if:* diffs contain fewer unnecessary changes, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.

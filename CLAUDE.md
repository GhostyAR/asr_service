# CLAUDE.md for ASR Service Management System

Project-specific instructions for Claude Code. See `docs/spec.md` for the full requirements doc (features, deliverables). This file covers decisions, conventions, and how to run things — don't duplicate the spec here.

## Stack

- Python 3.12, FastAPI (async), SQLAlchemy 2.0 async ORM, asyncpg, PostgreSQL
- Alembic for migrations
- JWT auth (access tokens only — no refresh tokens for this scope)
- Jinja2 + Bootstrap 5 + vanilla JS (ES6+, no frontend framework)
- httpx (async) for ASR service calls
- Docker Compose
- pytest + httpx.AsyncClient for tests

**Architecture decision: fully async.** All DB access uses SQLAlchemy 2.0 async sessions (`AsyncSession`, `asyncpg` driver). Don't mix in sync sessions anywhere — the ASR calls and status auto-refresh depend on this being consistent end to end.

## Commands

```bash
# Run
docker compose up

# Migrations
alembic revision --autogenerate -m "message"
alembic upgrade head

# Tests
pytest

# Seed data
python -m app.db.seed
```

## Folder Structure

```
app/
  api/        # route definitions
  core/       # config, security, utilities
  db/         # SQLAlchemy models, session, repositories
  schemas/    # Pydantic models
  services/   # business logic (ASR integration, file processing)
```

- Repository pattern: data access lives in `app/db/`, business logic in `app/services/`, routes stay thin and call services.
- Dependency injection for DB sessions and services via FastAPI `Depends`.
- Errors surfaced with `HTTPException`; no bare exceptions leaking to routes.
- Logging via the standard `logging` module, INFO/WARNING/ERROR levels — no print statements.
- Config via environment variables loaded with `python-dotenv`; never hardcode secrets.

## Coding Standards

- PEP 8, full type hints (PEP 484) on everything.
- Docstrings (Google style) on public classes and functions.
- Models: `User`, `AudioFile`, `TranscriptionRequest`, `TranscriptionResult` — define relationships with explicit cascade rules.

### Frontend
- Drag & drop via HTML5 Drag and Drop API.
- Bootstrap progress bars for upload progress.
- HTML5 `<audio>` for playback; waveform via wavesurfer.js.
- Status auto-refresh via `setInterval` polling — no WebSockets for this scope.
- TXT export via a GET endpoint triggering browser download.
- Responsive layout, mobile and desktop.

## Security (scoped to project size — don't add beyond this list)

- Password hashing: bcrypt.
- JWT access tokens (no refresh token flow).
- File upload validation: restrict to audio MIME types, cap file size.
- Secrets in `.env`, never in code.

Explicitly out of scope unless the internship spec is updated to require it: rate limiting, CSP/security headers, HTTPS/reverse-proxy config, refresh tokens. Don't add these speculatively.

## Testing

- Unit tests: services, repositories, utility functions.
- Integration tests: API endpoints via `httpx.AsyncClient`.
- Cover: auth flow, file upload, ASR integration (mock the external ASR call), status transitions.
- Target >80% coverage on `app/services/` and `app/db/`.
- **Never run pytest on the local machine.** Python dependencies cannot be resolved locally — the project has native/OS-level deps that only exist inside the Docker image.
- Always run tests inside the project's Docker container, e.g.:
  docker compose exec <service_name> pytest
  (or `docker compose run --rm <service_name> pytest` if the container isn't already up)
- **After running the test suite, restart the container before doing anything else.**
  The test suite drops all database tables as part of its logic tests, so the database
  is left empty/broken after a pytest run.
  Do this before trying to inspect data, run the app manually, or continue development —
  otherwise you'll be looking at an empty/broken database and may misdiagnose it as a bug.

## Docker

- `Dockerfile` for the backend service.
- `docker-compose.yml`: backend + Postgres, named volume for Postgres data, healthchecks on both services, restart policy `unless-stopped`.
- All config through `.env` (provide `.env.example` committed to the repo).
- **Subagent worktrees:** Before starting a new Docker stack, check if the main stack is already running (`docker compose ps` / `docker ps`). The worktree directory is a subdirectory of the repo root, and the main compose stack bind-mounts the repo root — so code changes made in a worktree are visible inside the already-running container. Use `docker compose exec <service_name> <cmd>` to run commands against it directly. Only start a separate stack if no stack is running, and use a unique `COMPOSE_PROJECT_NAME` to avoid container-name collisions (the compose file uses hardcoded `container_name` values like `asr_app`).

## Definition of Done (per milestone)

A milestone is complete only when:
1. It runs cleanly via `docker compose up` from a clean clone.
2. Relevant tests pass (`pytest`).
3. Swagger (`/docs`) reflects the new endpoints correctly.
4. No unrelated files were touched.

## General Working Guidelines

### 1. Think Before Coding
Don't assume, don't hide confusion, surface tradeoffs.
- State assumptions explicitly; if uncertain, ask.
- If multiple interpretations exist, present them — don't pick silently.
- If a simpler approach exists, say so.
- If something is unclear, stop and ask rather than guessing.

### 2. Simplicity First
Minimum code that solves the problem. Nothing speculative.
- No features beyond what's in `docs/spec.md`.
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

**These guidelines are working if:** diffs contain fewer unnecessary changes, fewer rewrites due to overcomplication, and clarifying questions come before implementation rather than after mistakes.
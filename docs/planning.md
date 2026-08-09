# Implementation Plan – Milestone‑by‑Milestone

Below is a step‑by‑step roadmap that takes the project from an empty repository to a fully functional, testable ASR‑service management system.  
Each milestone is designed to be **self‑contained**: after completing it you can start the containers, run the API, and exercise the new functionality with manual checks or automated tests before moving on to the next step.

---

## 📦 Milestone 0 – Project Scaffold & DevOps Foundations
**Goal:** A runnable "hello‑world" service with Docker, environment handling, async database support, and migration scaffolding.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| What to add | Why it makes the milestone runnable/testable |
|------------|----------------------------------------------|
| **Folder structure**<br>`app/` (empty Python package), `tests/`, `docker/`, `alembic/` (via `alembic init alembic`), `scripts/` (optional) | Gives a predictable place for code, tests, and container configs. |
| **Configuration**<br>`.env.example` (POSTGRES_*, SECRET_KEY, ASR_SERVICE_URL, DEBUG, ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM), `.gitignore`, `requirements.txt` (fastapi, uvicorn[standard], sqlalchemy[asyncio], asyncpg, alembic, python‑dotenv, pydantic, bcrypt, python‑multipart, httpx, loguru) | Allows the app to be configured without touching code; Docker Compose will read the `.env`. Uses **asyncpg** and SQLAlchemy 2.0 async mode. |
| **Docker Compose**<br>`docker-compose.yml` defining two services: `db` (postgres:15) and `app` (builds from `Dockerfile`). Include a named volume for Postgres data, expose `app:8000`, and add a `healthcheck` for both services (e.g., `curl -f http://localhost:8000/health || exit 1` for app, `pg_isready -U $$POSTGRES_USER` for db). | One‑command start‑up (`docker compose up --build`) yields a running API and DB with health checks. |
| **Dockerfile** (multi‑stage optional) that copies `requirements.txt`, installs dependencies, copies `app/`, and sets `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]`. | Guarantees reproducible builds. |
| **Alembic setup**<br>`alembic.ini` and `env.py` pointing to the SQLAlchemy async URL from env (`postgresql+asyncpg://...`). Create an empty `alembic/versions/` folder. | Enables schema migrations from the very start using async driver. |
| **Minimal FastAPI app**<br>`app/main.py` with a single `GET /health` returning `{"status": "ok"}`. Include basic logging config (using loguru). | Provides an immediate smoke test (`curl http://localhost:8000/health`). |
| **Basic test suite**<br>`tests/test_health.py` using `httpx.AsyncClient` with the app's `TestClient` (or actual running container) to assert 200. Run via `pytest`. | Guarantees the test runner works and gives a green light after each step. |

**Success criteria:** `docker compose up --build` → API responds to `/health`. `pytest` passes. ✓ VERIFIED

---

## 🔐 Milestone 1 – User Authentication (JWT) + Repository Layer
**Goal:** Users can register, log in, and access protected routes. Auth‑related code is isolated, uses async DB session, and introduces the Repository Pattern.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| `users` table: `id` (PK, UUID), `email` (unique, indexed), `hashed_password`, `is_active` (bool, default True), `created_at` (timestamp). | – |

| Folder / Code Additions |
|--------------------------|
| `app/db/models/user.py` – SQLAlchemy model (async‑compatible). |
| `app/db/repositories/user_repo.py` – `UserRepository` with async methods: `get_by_email`, `create`, `get`. |
| `app/schemas/user.py` – Pydantic schemas (`UserCreate`, `UserRead`, `Token`). |
| `app/core/security.py` – `hash_password`, `verify_password`, `create_access_token`, `decode_token`. |
| `app/api/deps.py` – `get_async_db` (dependency yielding AsyncSession) and `get_current_user` (JWT → user). |
| `app/api/v1/endpoints/auth.py` – `POST /register`, `POST /login` (returns JWT), `GET /me` (protected). |
| `app/api/v1/api.py` – include the auth router under `/auth`. |
| `app/core/config.py` – load `SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `ALGORITHM` from env. |
| Alembic migration: create `users` table + indexes. |
| Frontend (Jinja2) templates: `templates/auth/register.html`, `templates/auth/login.html`, `templates/base.html` (Bootstrap 5). Simple form handling with vanilla JS (fetch API) to POST to `/auth/*` and store token in `localStorage`. |
| Tests: <br>• `tests/test_auth_register.py` (duplicate email validation, password hashing). <br>• `tests/test_auth_login.py` (correct/incorrect credentials, token format). <br>• `tests/test_protected_route.py` (access with/without token). <br>• `tests/test_user_repo.py` (unit tests for UserRepository using PostgreSQL async engine). |
| Update Dockerfile to `COPY ./app ./app` (already done). No new services needed. |

**Success criteria:** ✓ VERIFIED
- Register a new user via `/auth/register` (HTML form or curl) → receive JWT.  
- Login via `/auth/login` → get token.  
- Access `/auth/me` with token → returns user data; without token → 401.  
- All related unit/integration tests pass.  
- The app still starts and `/health` works.

---

## 📤 Milestone 2 – File Upload (Drag & Drop, Progress Bar, Audio Validation)
**Goal:** Authenticated users can upload audio files; files are stored on disk, metadata saved in DB via repositories, and upload progress is shown in the UI.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| `audio_files`: `id` (PK, UUID), `user_id` (FK → users.id), `filename` (original name), `stored_filename` (uuid + ext), `file_path` (relative to uploads folder), `uploaded_at` (timestamp), `mime_type`, `file_size`, `sha256_checksum` (unique). | – |

| Folder / Code Additions |
|--------------------------|
| `app/db/models/audio_file.py` – SQLAlchemy model + relationship to `User`. |
| `app/db/repositories/audio_file_repo.py` – `AudioFileRepository` with async methods: `create`, `get_by_user` (with search/pagination), `get_by_id` (with ownership check), `get_by_checksum`, `delete`. |
| `app/schemas/audio_file.py` – Pydantic schemas (`AudioFileCreate`, `AudioFileRead`). |
| `app/services/storage.py` – functions: `save_upload_file(upload_file, user_id) → dict` (writes to `./uploads/<user_id>/<uuid>.<ext>`, computes SHA256, validates MIME type and extension), `get_file_path(stored_path, upload_dir)`, `validate_upload(filename, content_type)`. |
| `app/api/v1/endpoints/uploads.py` – `POST /upload` (multipart/form-data, 25MB limit, calls storage service then repo to persist). Returns file metadata. Protected with `get_current_user`. <br>• `GET /files` (protected) – paginated list of user's uploads with optional search. <br>• `GET /files/{file_id}/download` (protected) – serves file with proper `Content-Disposition`. |
| Update `app/api/v1/api.py` to include upload router under `/uploads`. |
| Add Alembic migration for `audio_files` table. |
| Frontend updates: <br>• Extend base template to include a dedicated upload section (drag‑and‑drop zone using HTML5 Drag and Drop API). <br>• Show Bootstrap progress bar updated via `XMLHttpRequest.upload.onprogress`. <br>• On success, add file to a "My Files" list (retrieved via `GET /files`). <br>• Only allow audio MIME types (`audio/*`). |
| Tests: <br>• `tests/test_audio_file_repo.py` (unit tests for repository, create, list, checksum). <br>• `tests/test_uploads.py` (consolidated integration tests for auth required, oversized file, invalid MIME, invalid extension, valid file). <br>• `tests/test_list_endpoint.py` (ensures user isolation on file listing). <br>• Use a temporary directory for uploads in test fixtures. |
| Ensure the `uploads/` directory is added to `.gitignore` and volume mount in `docker-compose.yml` (`./uploads:/app/uploads`). |

**Success criteria:** ✓ VERIFIED
- Logged‑in user can drag an `.mp3`/`.wav` file onto the zone, see a progress bar, and get a success toast.  
- Uploaded file appears in a "My Files" list (endpoint `/files`).  
- File is stored on disk under `uploads/<user_id>/<uuid>.<ext>`.  
- Backend returns 400 for non‑audio files or oversized uploads.  
- All related tests pass.

---

## 📋 Milestone 3 – Request Submission & ASR Integration (Background Processing)
**Goal:** Users can submit an uploaded file for transcription; the request is persisted, processed asynchronously (using FastAPI `BackgroundTasks` that call an async service), and the result is stored. Status and transcript are retrievable.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| `transcription_requests`: `id` (PK, UUID), `user_id` (FK), `audio_file_id` (FK → audio_files.id), `status` (enum: `pending`, `processing`, `completed`, `failed`), `created_at`, `updated_at`, `completed_at` (nullable), `result_text` (text, nullable), `error_message` (text, nullable), `stored_filename` (string, copied from AudioFile at creation). | – |

| Folder / Code Additions |
|--------------------------|
| `app/db/models/transcription_request.py` – model with relationships to `User` and `AudioFile`. |
| `app/db/repositories/transcription_request_repo.py` – `TranscriptionRequestRepository` with async methods: `create`, `get`, `get_by_id_and_user`, `get_by_user` (with search, status, audio_file_id, pagination), `get_by_audio_file`, `get_by_user_simple`, `update_status`, `update_result`, `update_error`. |
| `app/schemas/transcription_request.py` – schemas: `TranscriptionRequestCreate` (just `audio_file_id`), `TranscriptionRequestRead` (includes all model fields). |
| `app/services/asr_client.py` – async wrapper around `httpx.AsyncClient` for POSTing audio file to ASR service `/transcribe`. Includes timeout (120s), retry logic (max 2 retries, 1s/2s backoff for transient errors), and error handling. Returns transcription text. |
| `app/services/request_service.py` – function `submit_transcription_request()` that creates a `TranscriptionRequest` record (status: pending), schedules a background task, and returns the request ID. The background task `_process_transcription_request()` creates its own async DB session, updates status to processing, retrieves audio file path, calls ASR client, and updates result or error. |
| `app/api/v1/endpoints/requests.py` – `POST /requests` (protected) → call service, return `TranscriptionRequestRead`. `GET /requests/{id}` (protected) → return request with result if completed. `GET /requests` (protected) → paginated list with search, status, and audio_file_id filters. |
| Register request router in `app/api/v1/api.py` under `/requests`. |
| Alembic migration for `transcription_requests` table + foreign keys. |
| Frontend updates: <br>• In the dashboard, each file row shows a "Transcribe" button. <br>• After submission, poll `GET /requests/{id}` every 2–3 seconds until status is `completed` or `failed`. <br>• On completion, display the transcript in a read‑only textbox. |
| Tests: <br>• `tests/test_audio_file_repo.py` – Unit tests for AudioFileRepository. <br>• `tests/test_audio_endpoint.py` – Integration tests for file serving and download. <br>• `tests/test_list_endpoint.py` – Integration test for paginated file listing. <br>• `tests/test_request_filter_search.py` – Integration tests for request filtering and pagination. <br>• Mock the ASR service using `httpx.MockTransport`. |
| Ensure `ASR_SERVICE_URL` and `ASR_TIMEOUT_SECONDS` are present in `.env.example`. |

**Success criteria:**  
- Logged‑in user can select an uploaded file and click "Transcribe".  
- Request appears in a list with status progressing from *pending* → *processing* → *completed*.  
- When completed, the transcript text is shown.  
- Backend returns appropriate error status if the ASR service fails.  
- All related unit/integration tests pass.

---

## 📋 Milestone 4 – Dashboard, Search, Filtering, and Audio Playback
**Goal:** Provide a unified dashboard where users can view their request and file history, filter/search, play audio, and visualize waveforms. Includes retry functionality for failed/completed requests.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| (No new tables needed; reuse existing ones.) | – |

| Folder / Code Additions |
|--------------------------|
| `app/api/v1/endpoints/requests.py` – Updated `GET /requests` to accept `search`, `status`, `audio_file_id`, `page`, `size` query parameters. Added `POST /requests/{request_id}/retry` endpoint (returns 201, only works on failed/completed requests). Returns paginated response with `PaginatedTranscriptionRequests` model. |
| `app/api/v1/endpoints/uploads.py` – Updated `GET /files` to accept `search`, `page`, `size`. Added `GET /files/{file_id}/download` endpoint. Added `PaginatedAudioFiles` response model. |
| `app/services/request_service.py` – Reuses `submit_transcription_request()` for retry logic. |
| `templates/dashboard.html` – Dashboard with two tables: My Files (with audio playback, waveform) and My Requests (with status badges, retry, transcript view). Includes search, filtering, pagination, polling, and modal for audio playback. |
| `static/js/wavesurfer.min.js` – WaveSurfer.js library for waveform visualization. |
| Tests: <br>• `tests/test_request_filter_search.py` (verify filtering and pagination). <br>• `tests/test_audio_endpoint.py` (ensure file serving works and returns correct `Content-Type`). |

**Success criteria:**  
- Dashboard loads and shows paginated lists of files and requests.  
- Search/filter controls correctly narrow the displayed items.  
- Audio player works and waveform visualizes the uploaded file.  
- Retry works for failed/completed requests (creates new request, returns 201).  
- Completed requests show transcript and allow TXT download.  
- All backend tests pass; manual UI verification passes.

---

## 📄 Milestone 5 – Export, Logging, Error Handling, and Final Polish
**Goal:** Add TXT export endpoint, enhance logging, ensure robust error handling, and generate full OpenAPI (Swagger) documentation.

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| (None required) | – |

| Folder / Code Additions |
|--------------------------|
| `app/api/v1/endpoints/requests.py` – add `GET /requests/{id}/download` (protected) that returns `PlainTextResponse` with the transcript and sets `Content-Disposition: attachment; filename="transcript.txt"`. |
| `app/core/logging.py` – configure structured logging (JSON format) using `loguru` (already added in requirements). Log requests, DB errors, ASR failures, and upload events. |
| `app/main.py` – import and configure logging on startup. |
| Exception handlers: <br>• Add `@app.exception_handler(HTTPException)` to return JSON error responses (`{ "detail": "..." }`). <br>• Add `@app.exception_handler(Exception)` for unhandled errors (log the traceback and return 500 with `{ "detail": "Internal server error" }`). |
| OpenAPI: ensure all Pydantic models have good `title`, `description`, and `examples`. Enable Swagger UI at `/docs` and ReDoc at `/redoc` (FastAPI provides these by default; just verify they are accessible). |
| Add a `makefile` or `scripts/` helper for common dev tasks: `make dev`, `make test`, `make lint` (using `flake8` or `ruff`). |
| Update `requirements.txt` with any new dependencies (e.g., `loguru` already present, `python-multipart` already present, `wrapt` if needed for logging). |
| Documentation: create a basic `README.md` in the repo root summarizing how to run the project, run tests, and generate API docs. |
| Tests: <br>• `tests/test_txt_download.py` (verify correct file content and headers). <br>• `tests/test_error_handling.py` (trigger 404, 400, 500 and check JSON shape). <br>• Ensure logging outputs to stdout (visible in `docker compose logs`). |
| Final smoke test: run the full stack, register a user, upload a file, transcribe, download TXT, and verify all UI features work. |

**Success criteria:**  
- TXT download endpoint returns proper plain‑text file with correct filename.  
- Structured JSON logs appear in container stdout/stderr.  
- Error responses are minimal JSON with status code and message.  
- Swagger UI at `/docs` is usable and reflects all endpoints.  
- All tests pass (unit, integration, and basic UI checks).  
- The application is ready for demonstration or further iteration.

---

### How to Use This Plan
1. **Start with Milestone 0** – get the Docker Compose stack running and verify `/health`.  
2. **Proceed sequentially** through Milestones 1‑5, committing after each milestone with a descriptive message (e.g., `feat: add user authentication`).  
3. After each milestone, run the corresponding test suite (`pytest tests/test_<feature>.py`) and do a quick manual check in the browser.  
4. If any step fails, roll back to the previous commit and fix the issue before continuing.  
5. Upon completing Milestone 5, you will have a fully functional, testable, and documented ASR service management system ready for demo or further enhancement.

---

*This plan ensures that every incremental step delivers a runnable system, facilitating early feedback, easier debugging, and a smooth development flow.*
# Implementation Plan – Milestone‑by‑Milestone

Below is a step‑by‑step roadmap that takes the project from an empty repository to a fully functional, testable ASR‑service management system.  
Each milestone is designed to be **self‑contained**: after completing it you can start the containers, run the API, and exercise the new functionality with manual checks or automated tests before moving on to the next step.

---

## 📦 Milestone 0 – Project Scaffold & DevOps Foundations
**Goal:** A runnable “hello‑world” service with Docker, environment handling, async database support, and migration scaffolding.
**Status:** ✅ IMPLEMENTED AND VERIFIED

| What to add | Why it makes the milestone runnable/testable |
|------------|----------------------------------------------|
| **Folder structure**<br>`app/` (empty Python package), `tests/`, `docker/`, `alembic/` (via `alembic init alembic`), `scripts/` (optional) | Gives a predictable place for code, tests, and container configs. |
| **Configuration**<br>`.env.example` (POSTGRES_*, SECRET_KEY, ASR_SERVICE_URL, DEBUG, ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM), `.gitignore`, `requirements.txt` (fastapi, uvicorn[standard], sqlalchemy[asyncio], asyncpg, alembic, python‑dotenv, pydantic, bcrypt, python‑multipart, httpx, loguru) | Allows the app to be configured without touching code; Docker Compose will read the `.env`. Uses **asyncpg** and SQLAlchemy 2.0 async mode. |
| **Docker Compose**<br>`docker-compose.yml` defining two services: `db` (postgres:15) and `app` (builds from `Dockerfile`). Include a named volume for Postgres data, expose `app:8000`, and add a `healthcheck` for both services (e.g., `curl -f http://localhost:8000/health || exit 1` for app, `pg_isready -U $$POSTGRES_USER` for db). | One‑command start‑up (`docker compose up --build`) yields a running API and DB with health checks. |
| **Dockerfile** (multi‑stage optional) that copies `requirements.txt`, installs dependencies, copies `app/`, and sets `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]`. | Guarantees reproducible builds. |
| **Alembic setup**<br>`alembic.ini` and `env.py` pointing to the SQLAlchemy async URL from env (`postgresql+asyncpg://...`). Create an empty `alembic/versions/` folder. | Enables schema migrations from the very start using async driver. |
| **Minimal FastAPI app**<br>`app/main.py` with a single `GET /health` returning `{"status": "ok"}`. Include basic logging config (using loguru). | Provides an immediate smoke test (`curl http://localhost:8000/health`). |
| **Basic test suite**<br>`tests/test_health.py` using `httpx.AsyncClient` with the app’s `TestClient` (or actual running container) to assert 200. Run via `pytest`. | Guarantees the test runner works and gives a green light after each step. |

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
| Tests: <br>• `tests/test_auth_register.py` (duplicate email validation, password hashing). <br>• `tests/test_auth_login.py` (correct/incorrect credentials, token format). <br>• `tests/test_protected_route.py` (access with/without token). <br>• `tests/test_user_repo.py` (unit tests for UserRepository using an in‑memory SQLite async engine). |
| Update Dockerfile to `COPY ./app ./app` (already done). No new services needed. |

**Success criteria:**  ✓ VERIFIED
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
| `audio_files`: `id` (PK, UUID), `user_id` (FK → users.id), `filename` (original name), `stored_filename` (uuid + ext), `file_path` (relative to uploads folder), `uploaded_at` (timestamp), `mime_type`, `file_size`. | – |

| Folder / Code Additions |
|--------------------------|
| `app/db/models/audio_file.py` – SQLAlchemy model + relationship to `User`. |
| `app/db/repositories/audio_file_repo.py` – `AudioFileRepository` with async methods: `create`, `get_by_user`, `get`, `delete`. |
| `app/schemas/audio_file.py` – Pydantic schemas (`AudioFileUploadResponse`, `AudioFileRead`). |
| `app/services/storage.py` – functions: `save_upload_file(upload_file, user_id) → AudioFile` (writes to `./uploads/<user_id>/<uuid>.<ext>`), `get_file_path(audio_file)`, `validate_audio_mime(file)`. |
| `app/api/v1/endpoints/uploads.py` – `POST /upload` (multipart/form-data, limited size, calls storage service then repo to persist). Returns file metadata. Protect with `get_current_user`. <br>• `GET /files` (protected) – list user’s uploads via repository. <br>• `GET /files/{file_id}/download` (protected) – serve file with proper `Content-Disposition`. |
| Update `app/api/v1/api.py` to include upload router under `/uploads`. |
| Add Alembic migration for `audio_files` table. |
| Frontend updates: <br>• Extend base template to include a dedicated upload section (drag‑and‑drop zone using HTML5 Drag & Drop API). <br>• Show Bootstrap progress bar updated via `XMLHttpRequest.upload.onprogress` or Fetch API with readable streams. <br>• On success, add file to a “My Files” list (retrieved via `GET /files`). <br>• Only allow audio MIME types (`audio/*`). |
| Tests: <br>• `tests/test_upload_valid_file.py` (correct mime, stored file, DB record via repo). <br>• `tests/test_upload_invalid_mime.py` (rejected). <br>• `tests/test_upload_auth_required.py` (401 without token). <br>• Use a temporary directory for uploads in test fixtures. |
| Ensure the `uploads/` directory is added to .gitignore entry and volume mount in `docker-compose.yml` (`./uploads:/app/uploads`). |

**Success criteria:** ✓ VERIFIED
- Logged‑in user can drag an `.mp3`/`.wav` file onto the zone, see a progress bar, and get a success toast.  
- Uploaded file appears in a “My Files” list (endpoint `/files`).  
- File is stored on disk under `uploads/<user_id>/`.  
- Backend returns 400 for non‑audio files or oversized uploads.  
- All related tests pass.

---

## 📋 Milestone 3 – Request Submission & ASR Integration (Background Processing)
**Goal:** Users can submit an uploaded file for transcription; the request is persisted, processed asynchronously (using FastAPI `BackgroundTasks` that call an async service), and the result is stored. Status and transcript are retrievable.

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| `transcription_requests`: `id` (PK, UUID), `user_id` (FK), `audio_file_id` (FK → audio_files.id), `status` (enum: `pending`, `processing`, `completed`, `failed`), `created_at`, `updated_at`, `completed_at` (nullable), `result_text` (text, nullable). | – |

| Folder / Code Additions |
|--------------------------|
| `app/db/models/transcription_request.py` – model with relationships to `User` and `AudioFile`. |
| `app/db/repositories/request_repo.py` – `TranscriptionRequestRepository` with async methods: `create`, `get`, `update_status`, `get_by_user`. |
| `app/schemas/transcription_request.py` – schemas: `TranscriptionRequestCreate` (just `audio_file_id`), `TranscriptionRequestRead` (includes status, result, timestamps). |
| `app/services/asr_client.py` – thin wrapper: `async def transcribe(audio_path: str) -> str` using `httpx.AsyncClient` to POST to `settings.ASR_SERVICE_URL` (expects JSON `{ "audio_path": ... }` or file upload – adapt to your mock/real service). Includes timeout and error handling. |
| `app/services/request_service.py` – function `submit_transcription_request(db, user_id, audio_file_id)` that creates a `transcription_requests` row with status `pending`, then schedules a background task (via `BackgroundTasks`) that calls an async helper: <br>```async def _process(request_id):<br>    await repo.update_status(request_id, "processing")<br>    try:<br>        audio_path = (await audio_file_repo.get(audio_file_id)).file_path<br>        result = await asr_client.transcribe(audio_path)<br>        await repo.update_result(request_id, result, "completed")<br>    except Exception as exc:<br>        await repo.update_error(request_id, str(exc), "failed")<br>```<br>The background task is added with `background_tasks.add_task(_process, request_id)`. |
| `app/api/v1/endpoints/requests.py` – `POST /requests` (protected) → call service, return `RequestRead`. `GET /requests/{request_id}` (protected) → return request with result if completed. |
| Register request router in `app/api/v1/api.py`. |
| Alembic migration for `transcription_requests` table + foreign keys. |
| Frontend updates: <br>• In the file list, each file shows a “Transcribe” button (disabled if already processed). <br>• Clicking sends POST to `/requests` with the file ID. <br>• After submission, **poll** `GET /requests/{id}` every 2–3 seconds (using `setInterval`) until status is `completed` or `failed`. Show spinner while polling. <br>• On completion, display the transcript in a read‑only textbox and enable a “Download TXT” button (see Milestone 5). |
| Tests: <br>• `tests/test_request_submit.py` (creates request, background task updates status). <br>• `tests/test_request_status_polling.py` (checks status transitions). <br>• `tests/test_request_auth_required.py` (401 without token). <br>• Mock the ASR service using `respx` or similar to return a fixed transcript. |
| Ensure any required environment variable for the ASR service URL is present in `.env.example`. |

**Success criteria:**  
- Logged‑in user can select an uploaded file and click “Transcribe”.  
- Request appears in a list with status progressing from *pending* → *processing* → *completed*.  
- When completed, the transcript text is shown and can be downloaded.  
- Backend returns appropriate error status if the ASR service fails.  
- All related unit/integration tests pass.

---

## 📋 Milestone 4 – Dashboard, Search, Filtering, and Audio Playback
**Goal:** Provide a unified dashboard where users can view their request history, filter/search, play audio, and visualize waveforms.

| DB Schema Changes | New Tables / Columns |
|-------------------|----------------------|
| (No new tables needed; reuse existing ones.) | – |

| Folder / Code Additions |
|--------------------------|
| `app/api/v1/endpoints/requests.py` – add query parameters to `GET /requests`: `search` (substring in filename or transcript), `status` filter, `page` & `size` for pagination. Return paginated list (uses repository methods with filtering). |
| `app/api/v1/endpoints/uploads.py` – add `GET /files` (protected) to list the current user’s audio files with pagination/search (repository). |
| `app/services/request_service.py` – helper functions to apply filters and pagination (reuse repository methods). |
| Frontend updates: <br>• Dashboard page (`templates/dashboard.html`) showing two tables: **My Files** and **My Requests**. <br>• Each table includes search boxes (client‑side debounced) and dropdowns for status filter. <br>• Pagination controls (simple prev/next or page numbers). <br>• Audio files row includes an HTML5 `<audio>` control with controls enabled; clicking plays the file. <br>• Waveform visualization: use a lightweight library (e.g., [wavesurfer.js](https://wavesurfer.xyz/)) initialized on the audio element; load the audio file via `fetch` and feed to WaveSurfer. <br>• Requests row shows status badge (color‑coded) and, if completed, a “View Transcript” button that opens a modal with the text and a download TXT link (see Milestone 5). |
| Static assets: place `wavesurfer.js` (or similar) in `static/js/` and initialize via a small inline script or module. |
| Tests: <br>• `tests/test_request_filter_search.py` (verify filtering and pagination). <br>• `tests/test_audio_endpoint.py` (ensure file serving works and returns correct `Content-Type`). <br>• Frontend logic can be spot‑tested manually; consider adding Cypress/Playwright later if desired. |
| Ensure static files are served by FastAPI (`app.mount("/static", StaticFiles(directory="static"), name="static")`). |

**Success criteria:**  
- Dashboard loads and shows paginated lists of files and requests.  
- Search/filter controls correctly narrow the displayed items.  
- Audio player works and waveform visualizes the uploaded file.  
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
# Frontend Test Issues — Playwright Testing Results

**Date:** 2026-08-10  
**Tester:** Playwright MCP server + CLI (curl)  
**Branch:** `test/test-currently-implemented-UI`  
**App URL:** http://localhost:8000  

## Summary

The FastAPI app runs and serves the Swagger UI (`/docs`) and health check (`/health`) successfully.
However, the frontend (HTML templates) is **not fully wired up** — multiple template routes are missing,
the dashboard crashes on render, and Milestone 4 features exist only as API endpoints with no
corresponding frontend UI.

---

## Task List

### 🔴 CRITICAL

#### ✅ Task 1: Add missing frontend routes (`/`, `/login`, `/register`, `/logout`) — **COMPLETE**
- **Files:** `app/main.py`, `templates/index.html` (new), `templates/auth/login.html`, `templates/auth/register.html`, `app/schemas/user.py`, `tests/test_frontend_routes.py` (new)
- **Root cause:** `base.html` template uses `url_for('index')`, `url_for('login')`,
  `url_for('register')`, and `url_for('logout')`, but only `/dashboard` had a route
  defined. This caused a **500 Internal Server Error** (NoMatchFound) on any template-rendering page.
- **Changes made:**
  1. Added `@app.get("/")` route serving `templates/index.html` (new landing page)
  2. Added `@app.get("/login")` route serving `templates/auth/login.html`
  3. Added `@app.get("/register")` route serving `templates/auth/register.html`
  4. Added `@app.get("/logout")` route — `RedirectResponse` to `/login` (303; JWT
     tokens can't be revoked server-side, so "clearing" is client-side via localStorage)
  5. Added `get_flashed_messages` no-op global to Jinja2 env (Flask pattern in
     `base.html` not provided by FastAPI — caused UndefinedError after routes fixed)
  6. Added `is_authenticated` property to `UserRead` schema (always True) so
     `base.html`'s `{% if current_user.is_authenticated %}` nav check works
  7. Fixed Jinja2 `TemplateSyntaxError` in `login.html` and `register.html` — the
     `{% block content %}` was never closed with `{% endblock %}` before
     `{% block scripts %}` opened
  8. Added `tests/test_frontend_routes.py` with 4 tests covering all new routes
- **Verify:** `curl http://localhost:8000/login` returns 200, `/dashboard` no longer
  500s (returns 401 without token, 200 with valid token). All 9 relevant tests pass.

#### ✅ Task 2: Start the ASR service container — **COMPLETE** (temporary mock)
- **Files:** `docker-compose.yml`, `.env`, `.env.example`, `mock_asr_service/main.py` (new),
  `mock_asr_service/Dockerfile` (new)
- **Root cause:** `ASR_SERVICE_URL` pointed to `http://asr-service:8000/transcribe` but no
  `asr-service` container existed in `docker-compose.yml`. All transcription requests failed
  with `[Errno -5] No address associated with hostname`. Additionally, the `.env` URL included
  `/transcribe` and the `ASRClient` appended `/transcribe` again, producing a double path
  (`http://asr-service:8000/transcribe/transcribe`).
- **Changes made:**
  1. Created `mock_asr_service/main.py` — a minimal FastAPI app with:
     - `GET /health` → `{"status": "ok"}`
     - `POST /transcribe` → `{"text": "hello world"}` (configurable via `MOCK_ASR_mock_text`)
  2. Created `mock_asr_service/Dockerfile` — builds the mock service with FastAPI, uvicorn,
     pydantic-settings, and python-multipart
  3. Added `asr-service` container to `docker-compose.yml`:
     - Uses `mock_asr_service/Dockerfile`
     - Container name: `asr-service`, internal port 8000, host port 8001
     - Healthcheck on `/health`
     - Environment: `MOCK_ASR_mock_text=hello world`
  4. Fixed `ASR_SERVICE_URL` in `.env` and `.env.example`:
     `http://asr-service:8000/transcribe` → `http://asr-service:8000`
     (the client already appends `/transcribe`)
- **Verify:** Submitted a transcription request end-to-end:
  - Upload audio file ✅ → file stored, file ID returned
  - Submit transcription request ✅ → `status: "pending"`
  - Background processing ✅ → ASR service called, request completed
  - Final status: `status: "completed"`, `result_text: "hello world"`
  - Direct mock test: `POST /transcribe` → `{"text":"hello world"}` ✅
  - Health check: `GET /health` → `{"status":"ok"}` ✅

### 🟠 HIGH

#### ✅ Task 3: Implement Milestone 4 UI features in `dashboard.html` — **COMPLETE**
- **File:** `templates/dashboard.html`
- **Problem was:** API endpoints exist for Milestone 4 (search, filter, audio playback, retry)
  but the dashboard template only had upload + file list (list-group with disabled download links).
  No UI for: viewing transcription requests (list/search/filter), audio playback with wavesurfer.js,
  retrying transcription requests, or exporting transcriptions (TXT download).
- **Changes made:**
  1. **Rebuilt `dashboard.html`** from list-group layout to two Bootstrap tables:
     - "My Files" table: Filename, Uploaded, Size, Actions (Download link + Play button)
     - "My Requests" table: Status (badge), Stored Filename, Requested, Result, Actions
  2. **Search/filter controls** added: `#search-files` + Apply for files; `#search-transcription`,
     `#filter-status` (pending/processing/completed/failed dropdown), Apply + Reset for requests.
     Both tables use debounced search on the API endpoints (`GET /uploads/files` and
     `GET /requests/` with page/size params).
  3. **`app/schemas/transcription_request.py`**: Added `stored_filename: str` to
     `TranscriptionRequestRead` (the model already had the column; the schema was missing it).
     This aligns the response with the design spec (section 226) so the dashboard can display
     the stored filename column.
  4. **`app/api/v1/endpoints/requests.py`**: Added `GET /api/v1/requests/{request_id}/download`
     endpoint returning `Response(content=result_text, media_type="text/plain")` with
     `Content-Disposition: attachment; filename="transcription-{id[:8]}.txt"`. Only available
     for completed requests with result_text (400 if not completed, 404 if not found, 401 if
     unauthenticated). Endpoint name `/download` matches the design spec (Milestone 5).
  5. **`templates/base.html`**: Added `<script src="/static/js/wavesurfer.min.js">` in `<head>`
     so wavesurfer is available globally for the audio playback modal.
  6. **Audio playback modal** (`#audioModal`): Play button on **file rows only** (not request rows,
     per design spec). Opens a modal with wavesurfer waveform. Audio is fetched as a blob via
     `XMLHttpRequest` with the Bearer token (`responseType: 'blob'`), converted to an
     `ObjectURL` via `URL.createObjectURL()`, and loaded into wavesurfer. `URL.revokeObjectURL()`
     is called on modal close to prevent memory leaks. Play/pause button, time display in footer.
  7. **Transcript modal** (`#transcriptModal`): "View Transcript" button on completed request rows
     fetches `GET /requests/{id}`, displays `result_text` in a read-only textarea. Footer has
     Export TXT button + Close.
  8. **Export TXT in BOTH places** (per user instruction): row-level Export TXT button on completed
     request rows AND in the transcript modal footer. Both call the server-side
     `GET /api/v1/requests/{request_id}/download` endpoint by opening it in a `_blank` link
     (server sets `Content-Disposition: attachment` to trigger browser download).
  9. **Retry**: Optimistic badge→`Pending` immediately on click (no confirmation dialog),
     success toast ("Retry submitted!"), error rollback + toast on failure. Uses existing
     `POST /requests/{id}/retry` endpoint.
  10. **Status polling**: `setInterval` every 3s, only when pending/processing rows exist.
      Page Visibility API (`visibilitychange` listener) pauses when tab hidden, fires immediately
      on tab focus.
  11. **Status badges**: `pending`→`bg-secondary`, `processing`→`bg-info`,
      `completed`→`bg-success`, `failed`→`bg-danger` — matching design spec colors.
  12. **Empty/loading states**: "No files uploaded yet" / "No transcription requests yet" +
      error states for failed API calls.
  13. Fixed `renderPagination`: uses data-attribute + event listener approach instead of fragile
      `toString().replace()` string manipulation.
- **New test file:** `tests/test_request_download.py` — 4 tests covering: completed download
  (200 + correct content/type/attachment header), non-completed (400), not-found (404), auth
  required (401).
- **Updated test file:** `tests/test_frontend_routes.py` — added 7 new tests for dashboard
  rendering, JS function presence, search/filter/polling controls, download link not disabled,
  audio/transcript modals. Also added 2 tests for login/register `window.location.href` fix.
- **Updated:** `tests/test_transcription_request_repo.py` — added `stored_filename="test.mp3"`
  to the `TranscriptionRequestRead` schema test to match the new required field.
- **Verify (live, via curl against running Docker app):**
  - Dashboard renders with My Files table, My Requests table, wavesurfer.js loaded — ✅
  - All 28 required JS functions present (loadFiles, loadRequests, renderFileTable,
    renderRequestTable, openAudioModal, closeAudioModal, retryRequest, viewTranscript,
    exportTxt, exportTxtFromRow, showToast, renderPagination, updatePolling, etc.) — ✅
  - All 11 tests in `test_frontend_routes.py` pass — ✅
  - All 4 tests in `test_request_download.py` pass — ✅
  - Full suite: 69 tests pass — ✅
  - Live flow: register → login → upload → submit request → ASR processes (mock) →
    download endpoint returns `text/plain` with `Content-Disposition: attachment` — ✅
  - Swagger `/docs` shows the new `GET /requests/{request_id}/download` endpoint — ✅

#### Task 4: Fix login/register template navigation
- **Files:** `templates/auth/login.html`, `templates/auth/register.html`
- **Problem:** Clicking "Register here" / "Login here" shows `alert(...)` instead of
  navigating to the corresponding page.
- **Steps:**
  1. In `login.html`: replace `alert('Redirect to register page')` with
     `window.location.href = '/register'`
  2. In `register.html`: replace `alert('Redirect to login page')` with
     `window.location.href = '/login'`
- **Verify:** Clicking the links navigates between pages

### 🟡 MEDIUM

#### Task 5: Fix file upload validation for HTTP clients without MIME type
- **Files:** `app/services/storage.py`, `app/api/v1/endpoints/uploads.py`
- **Problem:** `validate_upload()` requires `content_type.startswith("audio/")`. When using
  `curl -F "file=@test.wav"` (no explicit MIME), curl sends `application/octet-stream`
  and upload fails with 400.
- **Decision needed:** Should MIME type be required (strict security) or should the server
  also validate by file extension as a fallback?
- **Steps (if extension-only fallback is accepted):**
  1. In `validate_upload()`, also allow uploads where the extension is valid even if
     MIME type is `application/octet-stream`
- **Verify:** `curl -F "file=@test_audio.wav"` succeeds

#### Task 6: Fix retry status behavior when ASR service is down
- **File:** `app/services/request_service.py` (or ASR client)
- **Problem:** When the ASR service is unreachable, retry creates a new request that
  immediately fails. There's no circuit breaker or graceful degradation.
- **Steps:**
  1. Add retry logic or backoff in the ASR client
  2. Optionally mark requests as `pending` instead of immediately `failed` when the
     ASR service is unreachable, and retry in the background
- **Verify:** Retried requests don't immediately fail when ASR service is down

### 🟢 LOW

#### Task 7: Add favicon
- **Problem:** `GET /favicon.ico` returns 404.
- **Steps:**
  1. Add a small favicon.ico to `static/`
  2. Add a route or use `StaticFiles` to serve it
- **Verify:** `curl http://localhost:8000/favicon.ico` returns 200

#### Task 8: Enable download button in dashboard file list
- **File:** `templates/dashboard.html` (in `renderFileList()` function)
- **Problem:** Download link is hardcoded as `disabled` with `href="#"`:
  ```html
  <a href="#" class="btn btn-outline-secondary btn-sm disabled" tabindex="-1" aria-disabled="true">Download</a>
  ```
- **Steps:**
  1. Change to a real download link: `/api/v1/uploads/files/${file.id}/download`
  2. Remove `disabled` and `aria-disabled`
  3. Remove `tabindex="-1"`
- **Verify:** Clicking download triggers file download

#### Task 9: Test Swagger UI "Authorize" flow end-to-end
- **Problem:** The Swagger UI "Authorize" button works (opens modal, accepts Bearer token),
  but the full interactive API testing flow wasn't fully exercised via Playwright.
- **Steps:**
  1. Use Playwright to click "Authorize" in Swagger UI
  2. Enter a Bearer token
  3. Test an authenticated endpoint (e.g., `GET /api/v1/uploads/files`) directly through Swagger UI
- **Verify:** Authenticated endpoints succeed via Swagger UI without errors

---

## Testing Notes

### How to test manually
```bash
# Start the app
docker compose up --build

# Register a user
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"TestPassword123"}'

# Login
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=test@example.com&password=TestPassword123" \
  | jq -r .access_token)

# Access dashboard (requires Bearer token in Authorization header)
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/dashboard
```

### Playwright browser testing
```bash
# Navigate to Swagger UI
# http://localhost:8000/docs

# To test dashboard via Playwright, set extra HTTP headers on the browser context:
# context.setExtraHTTPHeaders({ 'Authorization': 'Bearer <token>' })
# page.goto('http://localhost:8000/dashboard')
```

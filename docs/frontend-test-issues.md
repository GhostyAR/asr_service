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

#### Task 3: Implement Milestone 4 UI features in `dashboard.html`
- **File:** `templates/dashboard.html`
- **Problem:** API endpoints exist for Milestone 4 (search, filter, audio playback, retry)
  but the dashboard template only has upload + file list. No UI for:
  - Viewing transcription requests (list/search/filter)
  - Audio playback with wavesurfer.js
  - Retrying transcription requests
  - Exporting transcriptions (TXT download)
- **Steps:**
  1. Add a "Transcription Requests" section to the dashboard
  2. Wire up the list endpoint to display requests with status badges
  3. Add search/filter controls (search text, status dropdown)
  4. Add wavesurfer.js audio playback for files with completed transcriptions
  5. Add retry button for failed/completed requests
  6. Add TXT export button per completed transcription
- **Verify:** UI shows requests, search works, audio plays, retry creates new request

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

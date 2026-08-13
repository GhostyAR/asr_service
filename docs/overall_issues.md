# Overall Issues — Systematic Debugging & Testing Summary

**Date:** 2026-08-10  
**Tester:** Systematic debugging skill (Playwright MCP + CLI/curl)  
**Branches:** `feature/implement_milestone4_UI_features`  

---

## Issues Found

### 🔴 CRITICAL

#### Issue 1: Login form fails with 422 + opaque error message — **FIXED**
- **Symptom:** On `/login`, entering credentials shows `alert("Error: [object Object]")` instead of logging in.
- **Root cause:** Login form `<input name="email">`, but server's `OAuth2PasswordRequestForm` expects `username`. The 422 response body has `detail` as an array of objects, and JS does `throw new Error(err.detail)` which stringifies to `[object Object]`.
- **Fix:** Renamed input `name="email"` → `name="username"`. Updated error handler: `Array.isArray(err.detail) ? err.detail.map(e => e.msg).join(', ') : (err.detail || 'Login failed')`.
- **Files:** `templates/auth/login.html`
- **Verify:** Login now returns 200 with JWT token.

#### Issue 2: Dashboard returns 401 after browser login (entirely inaccessible) — **FIXED**
- **Symptom:** After login JS stores JWT in localStorage, `window.location.href = '/dashboard'`, browser navigates without Authorization header → 401.
- **Root cause:** JWT stored in localStorage (client-side only) but `get_current_user` uses `OAuth2PasswordBearer` which reads exclusively from the Authorization request header. Browser navigation never sends this header.
- **Fix:** Switched to httpOnly cookie. Login endpoint calls `response.set_cookie(key="access_token", value=access_token, httponly=True, samesite="lax", max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60)`. `get_current_user` checks cookie as fallback: `token = token or request.cookies.get("access_token")` with `auto_error=False`.
- **Files:** `app/api/v1/endpoints/auth.py`, `app/api/deps.py`
- **Verify:** Dashboard accessible via cookie navigation, 401 without cookie.

#### Issue 3: Navbar shows Login/Register instead of Dashboard/Logout when authenticated — **FIXED**
- **Symptom:** Even when dashboard renders, navbar shows "Login" and "Register" links.
- **Root cause:** `base.html` checks `{% if current_user.is_authenticated %}`. `get_current_user()` returns a SQLAlchemy `User` model (from `UserRepository.get()`), not the Pydantic `UserRead` schema. The `is_authenticated` property was only defined on `UserRead`.
- **Fix:** Added `@property def is_authenticated(self) -> bool: return True` to the SQLAlchemy `User` model.
- **Files:** `app/db/models/user.py`
- **Verify:** Navbar shows Dashboard/Logout when authenticated, Login/Register when not.

#### Issue 4: Download links and Export TXT fail with 401 — **FIXED**
- **Symptom:** File download links (`<a href="/api/v1/uploads/files/{id}/download" target="_blank">`) and Export TXT functions trigger 401.
- **Root cause:** Same auth architecture issue. Plain `<a>` tag navigation and `link.click()` don't include Bearer from localStorage.
- **Fix:** Fixed by cookie-based auth — browser sends httpOnly cookies automatically on all navigation including `_blank` links.
- **Files:** `templates/dashboard.html` (download links, export functions)
- **Verify:** Download links and export functions work with cookie auth.

#### Issue 10: No client-side auth guard on dashboard JS (Bearer null) — **FIXED**
- **Symptom:** If localStorage has no token, dashboard JS sets `Authorization: 'Bearer null'` and all API calls fail silently with 401 without redirect.
- **Root cause:** `const token = localStorage.getItem('access_token')` returns `null` (string "null") when item doesn't exist, and header is set unconditionally.
- **Fix:** `authHeaders()` returns `{}` when no token instead of `{'Authorization': 'Bearer null'}`. All XHR `setRequestHeader` calls guarded with `if (token)`.
- **Files:** `templates/dashboard.html`
- **Verify:** No `Bearer null` in requests; graceful degradation when no auth.

---

### 🟠 HIGH

#### Issue 5: Upload validation crashes with 500 on None content_type — **FIXED**
- **Symptom:** `curl -F "file=@test.wav"` returns 500 instead of accepting file or proper 400.
- **Root cause:** `validate_upload()` calls `content_type.startswith("audio/")` without null check. When client doesn't provide content_type, it's `None`, causing `AttributeError`.
- **Fix:** Added `if content_type is not None and content_type != "application/octet-stream": if not content_type.startswith("audio/"): return False`. Null and `application/octet-stream` pass the MIME check when the extension is valid.
- **Files:** `app/services/storage.py:63-82`
- **Status:** Fixed during audio blob dedup work (content-addressable storage restructuring).

#### Issue 6: Upload without MIME type — extension-only fallback — **FIXED**
- **Symptom:** Clients like curl sending `application/octet-stream` still rejected by MIME-only check.
- **Root cause:** MIME-only validation rejects valid files from simple HTTP clients.
- **Fix:** Extension is now the authoritative guard (`allowed_extensions` check runs first); MIME type is only checked when it is a specific non-audio type (e.g. `text/plain`). `application/octet-stream` and `None` pass when the extension is valid audio.
- **Files:** `app/services/storage.py:63-82`
- **Status:** Fixed during audio blob dedup work.

#### Audio Blob Deduplication — **COMPLETE**
- **Summary:** Split `audio_files` table into `audio_blobs` (content-addressable, deduplicated by SHA-256 checksum) and `audio_files` (per-user records with `blob_checksum` FK). Eliminated the `unique=True` constraint on `sha256_checksum` that caused 500 errors when different users uploaded identical files.
- **Key changes:**
  - `AudioBlob` model: `sha256_checksum` as PK; `ON CONFLICT DO NOTHING` for concurrent-safe dedup
  - `AudioFile` model: removed blob-level columns, added `blob_checksum` FK → `audio_blobs.sha256_checksum`
  - `TranscriptionRequest` model: removed denormalized `stored_filename` column
  - `AudioFileRead` / `TranscriptionRequestRead` schemas: flatten blob fields via `@computed_field` to preserve API contract
  - Upload endpoint: `AudioBlobRepository.get_or_create()` → `AudioFileRepository.create(blob_checksum=...)`
  - Download endpoint: resolves `file_path`/`mime_type` via `audio_file.blob` relationship
- **Verification:** 103 tests pass (including 5 new blob/dedup tests); cross-user identical upload produces 1 blob + 2 file rows.

#### Logout cookie not cleared — **FIXED** (bonus)
- **Symptom:** After logout, cookie persisted in browser; dashboard still accessible.
- **Root cause:** `logout()` called `response.delete_cookie` on the injected `Response` parameter, but returned a `RedirectResponse` (a different object). Cookie deletion was never sent in the response.
- **Fix:** Create `RedirectResponse` first, then call `response.delete_cookie()` on it before returning.
- **Files:** `app/main.py`

---

### 🟡 MEDIUM

#### Issue 7: No "Submit Transcription Request" UI — **FIXED** (in prior session)
- **Symptom:** Dashboard shows file list and request table, but no UI to submit transcription requests.
- **Root cause:** API endpoint `POST /api/v1/requests/` exists but no frontend form/button.
- **Fix:** Added "Transcribe" button on file rows, submission flow via API.
- **Files:** `templates/dashboard.html`
- **Status:** Fixed in prior session (Task 3: Milestone 4 UI rebuild).

---

### 🟢 LOW

#### Issue 8: Debug print() statement leaks JWT tokens — **FIXED**
- **Symptom:** Every authenticated request prints token to server logs.
- **Root cause:** `app/api/deps.py:25` had `print(f"Token received: {token}")` — debug code left in production, violates project "no print statements" rule.
- **Fix:** Removed the print statement; replaced with proper logging.
- **Files:** `app/api/deps.py`
- **Verify:** No token leakage in Docker logs.

#### Issue 9: Favicon missing (404) — **NOT FIXED** (scoping)
- **Symptom:** `GET /favicon.ico` returns 404.
- **Fix (recommended):** Add `favicon.ico` to `static/` directory.
- **Status:** Identified during debugging but not fixed — cosmetic issue, out of auth scope.

#### Issue 11: showToast renders inside upload result area — **NOT FIXED** (scoping)
- **Symptom:** Toast messages (e.g., "Retry submitted!") appear inside the upload section's `#upload-result` div, visually confusing.
- **Root cause:** `showToast()` calls `showResult()` which targets `#upload-result` instead of a dedicated toast area.
- **Fix (recommended):** Create a dedicated toast container at the top of the page or use Bootstrap 5 toast component.
- **Files:** `templates/dashboard.html:169-171`
- **Status:** Identified but not fixed — cosmetic issue.

---

## Frontend Routes & Milestone 4 UI (from `docs/frontend-test-issues.md`)

#### Task 1: Add missing frontend routes (`/`, `/login`, `/register`, `/logout`) — **COMPLETE**
- **Files:** `app/main.py`, `templates/index.html` (new), `templates/auth/login.html`, `templates/auth/register.html`, `app/schemas/user.py`, `tests/test_frontend_routes.py` (new)
- **Changes:**
  1. Added `@app.get("/")` route serving `templates/index.html`
  2. Added `@app.get("/login")` route serving `templates/auth/login.html`
  3. Added `@app.get("/register")` route serving `templates/auth/register.html`
  4. Added `@app.get("/logout")` route — `RedirectResponse` to `/login` (303)
  5. Added `get_flashed_messages` no-op global to Jinja2 env (Flask pattern in `base.html`)
  6. Added `is_authenticated` property to `UserRead` schema (always True) for nav check
  7. Fixed `{% block content %}` not closed with `{% endblock %}` in login.html and register.html
  8. Added `tests/test_frontend_routes.py` with 4 tests
- **Verify:** All routes return 200, `/dashboard` returns 401 without token, 200 with valid token.

#### Task 2: Start the ASR service container — **COMPLETE**
- **Files:** `docker-compose.yml`, `.env`, `.env.example`, `mock_asr_service/main.py` (new), `mock_asr_service/Dockerfile` (new)
- **Changes:**
  1. Created `mock_asr_service/main.py` — minimal FastAPI app with `GET /health` and `POST /transcribe`
  2. Created `mock_asr_service/Dockerfile`
  3. Added `asr-service` container to `docker-compose.yml` (port 8001, healthcheck)
  4. Fixed `ASR_SERVICE_URL` in `.env`: `http://asr-service:8000/transcribe` → `http://asr-service:8000`
- **Verify:** End-to-end transcription flow works (upload → submit → ASR processes → completed).

#### Task 3: Implement Milestone 4 UI features — **COMPLETE**
- **File:** `templates/dashboard.html`
- **Changes:**
  1. Rebuilt dashboard: two Bootstrap tables (My Files, My Requests) replacing list-group
  2. Search/filter controls for both tables
  3. `stored_filename` added to `TranscriptionRequestRead` schema
  4. `GET /requests/{request_id}/download` endpoint (text/plain, Content-Disposition attachment)
  5. wavesurfer.js loaded in base.html for audio playback modal
  6. Audio playback modal (file rows only) with wavesurfer waveform, blob fetch, ObjectURL cleanup
  7. Transcript modal with readonly textarea + Export TXT
  8. Export TXT in both row button and modal footer
  9. Retry with optimistic badge update + success/error toast
  10. Status polling via setInterval (3s) when pending/processing rows exist, page visibility API
  11. Status badges: pending→bg-secondary, processing→bg-info, completed→bg-success, failed→bg-danger
  12. Empty/loading/error states for tables
  13. Fixed renderPagination with data-attribute + event listener approach
- **Tests:** `tests/test_request_download.py` (4 tests), `tests/test_frontend_routes.py` (11 tests)
- **Verify:** 69 tests pass, live flow verified end-to-end.

#### Task 4: Fix login/register template navigation — **COMPLETE**
- **Files:** `templates/auth/login.html`, `templates/auth/register.html`
- **Changes:**
  1. `login.html`: `alert(...)` → `window.location.href = '/register'`
  2. `register.html`: `alert(...)` → `window.location.href = '/login'`
- **Verify:** Clicking links navigates between pages.

---

## Testing Notes

### Manual testing
```bash
# Start the app
docker compose up --build

# Register a user
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"test@example.com","password":"TestPassword123"}'

# Login (cookie-based auth)
curl -c cookies.txt -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "username=test@example.com&password=TestPassword123"

# Access dashboard with cookie
curl -b cookies.txt http://localhost:8000/dashboard

# Access API with cookie
curl -b cookies.txt http://localhost:8000/api/v1/auth/me
```

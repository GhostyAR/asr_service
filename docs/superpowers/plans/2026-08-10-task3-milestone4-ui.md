# Milestone 4 UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire up the Milestone 4 UI features (file table with download + audio playback, request table with search/filter/pagination, status badges, retry with optimistic status update + success toast, transcript modal with TXT export) into `templates/dashboard.html`, and add the wavesurfer.js include to `base.html`.

**Architecture:** The backend API endpoints for most Milestone 4 features already exist (search/filter/pagination on `/requests/`, retry endpoint, download endpoint, file list endpoint). Two backend changes are needed: (1) add `stored_filename` to `TranscriptionRequestRead` schema (the design spec already expects it, but the code doesn't have it yet), and (2) a new `GET /api/v1/requests/{id}/download` endpoint for TXT export (matching design spec Milestone 5's endpoint design). The dashboard template is rebuilt to match the design spec (section 3.1–3.7 of `docs/superpowers/specs/2026-08-08-milestone-4-dashboard-search-filter-playback-design.md`): Bootstrap tables, debounced search, pagination, a shared audio modal with wavesurfer.js for file rows, a transcript modal for completed requests, and `setInterval`-based polling that only runs when pending/processing requests exist.

**Tech Stack:** Jinja2 + Bootstrap 5 + vanilla ES6 JavaScript, wavesurfer.js (already vendored at `static/js/wavesurfer.min.js`), FastAPI httpx.AsyncClient for test integration.

**Decision Log (from Grill Me session):**
1. HTTP mechanism → `XMLHttpRequest` (match existing code)
2. wavesurfer auth → blob fetch via XHR with Bearer token → `ObjectURL` → wavesurfer `load()`, `revokeObjectURL()` on modal close
3. Playback UX → shared modal (Option C) for **file rows only** (per design spec 3.1/3.2; request rows do NOT have Play buttons)
4. Modal content → waveform + controls in body (audio modal); transcription text textarea + TXT download button in footer (transcript modal)
5. TXT export → server-side endpoint `GET /api/v1/requests/{id}/download` → `text/plain` with `Content-Disposition: attachment; filename="transcript.txt"` (endpoint name from design spec Milestone 5, not `/export`)
6. Request row info → status badge, stored_filename, date, result snippet, error msg; action buttons: Retry + View Transcript + Export TXT (for completed/failed). Export TXT button is on BOTH the request row AND inside the transcript modal (intentional).
7. Retry feedback → optimistic badge→`pending` on success (no confirmation dialog), error toast on failure, success toast on success, polling continues

**Design Spec Alignment Notes:**
- Section 3.1: Request table columns = Status, Stored Filename, Requested, Actions(Retry, View Transcript). Plan adds Export TXT button to actions for completed requests (intentional deviation).
- Section 3.2: Play button on file rows → opens audio modal. Request rows do NOT have Play buttons.
- Section 3.4: Poll `GET /requests` every 2-3s via `setInterval`, only when pending/processing exists, pause on tab hidden, fire on visibility change.
- Section 3.5: Empty states ("No files uploaded yet" / "No transcription requests yet") and loading states.
- Section 3.6: Transcript modal fetches `GET /requests/{id}` → read-only textarea + Download TXT button + Close button.
- Section 202-206: Endpoint is `GET /requests/{id}/download` → `PlainTextResponse` with `Content-Disposition: attachment; filename="transcript.txt"`.
- Section 226: `TranscriptionRequestRead` includes `stored_filename: str` (design spec expects this; actual code does NOT have it → Task 1 adds it).

## Global Constraints

- All DB access is async SQLAlchemy 2.0 (no sync sessions).
- Frontend uses no framework — vanilla ES6+.
- Auth: JWT access token in `localStorage['access_token']`, sent as `Bearer` header.
- wavesurfer.js is already vendored at `static/js/wavesurfer.min.js`.
- Match existing code style: `XMLHttpRequest` for new API calls.
- Status values: `pending`, `processing`, `completed`, `failed`
- Status badge colors: pending→`bg-secondary`, processing→`bg-info`, completed→`bg-success`, failed→`bg-danger`
- Backend changes required: new export endpoint + `stored_filename` in schema.
- CLAUDE.md testing: integration tests via `httpx.AsyncClient`; cover auth flow, file upload, ASR integration (mocked), status transitions.
- **Testing must happen inside the Docker container** (`docker compose exec backend pytest`) because dependency resolution (asyncpg, SQLAlchemy 2.0 async drivers, python-multipart, wavesurfer.js vendoring) is handled by Docker — running pytest locally may fail without the proper environment. All test commands in this plan should be run via `docker compose exec backend pytest ...` after `docker compose up -d`.

---

### Task 1: Add `stored_filename` to `TranscriptionRequestRead` schema

**Files:**
- Modify: `app/schemas/transcription_request.py`

**Interfaces:**
- Consumes: `TranscriptionRequest` model (already has `stored_filename` column at line 40)
- Produces: `TranscriptionRequestRead` schema includes `stored_filename: str`

**Note:** The design spec (section 226) already lists `stored_filename: str` as part of `TranscriptionRequestRead`, but the actual code does not include it. This task adds it to align code with the design.

- [ ] **Step 1: Run existing tests to verify current state**

Run: `pytest tests/test_request_filter_search.py tests/test_request_submit.py -v`
Expected: PASS

- [ ] **Step 2: Add `stored_filename` to the schema**

In `app/schemas/transcription_request.py`, add after `error_message: Optional[str] = None`:
```python
    stored_filename: str
```

- [ ] **Step 3: Run tests to verify they still pass**

Run: `pytest tests/test_request_filter_search.py tests/test_request_submit.py -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add app/schemas/transcription_request.py
git commit -m "feat: expose stored_filename in TranscriptionRequestRead schema"
```

---

### Task 2: Add new `GET /api/v1/requests/{id}/download` endpoint for TXT export

**Files:**
- Modify: `app/api/v1/endpoints/requests.py` (add download route + `Response` import)
- Test: `tests/test_request_download.py` (new file)

**Interfaces:**
- Consumes: `TranscriptionRequestRepository.get_by_id_and_user()` (already exists)
- Produces: `GET /api/v1/requests/{request_id}/download` → 200 + `Response(content=text, media_type="text/plain")` with `Content-Disposition: attachment`

Matches design spec Milestone 5 (section 202-206): `GET /requests/{id}/download` → `PlainTextResponse` with `Content-Disposition: attachment; filename="transcript.txt"`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_request_download.py`:
```python
"""
Integration tests for the transcription request TXT download endpoint.
"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


@pytest.mark.asyncio
async def test_download_transcription_completed(
    client: AsyncClient, db: AsyncSession, test_user, test_audio_file
):
    """Download a completed transcription request as TXT."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="download_test.mp3",
    )
    await repo.update_result(req.id, "Hello world transcription", str(test_user.id))

    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert response.text == "Hello world transcription"
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert "attachment" in response.headers["content-disposition"]


@pytest.mark.asyncio
async def test_download_transcription_not_completed(
    client: AsyncClient, db: AsyncSession, test_user, test_audio_file
):
    """Downloading a non-completed request returns 400."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="pending_download.mp3",
    )

    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_download_transcription_not_found(
    client: AsyncClient, test_user
):
    """Downloading a non-existent request returns 404."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    fake_id = str(uuid4())
    response = await client.get(
        f"/api/v1/requests/{fake_id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_download_transcription_auth_required(client: AsyncClient):
    """Download endpoint requires authentication."""
    response = await client.get(f"/api/v1/requests/{uuid4()}/download")
    assert response.status_code == 401
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_request_download.py -v`
Expected: FAIL — `404 Not Found` (endpoint doesn't exist yet)

- [ ] **Step 3: Add the `Response` import and download endpoint**

In `app/api/v1/endpoints/requests.py`, update import line 1:
```python
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, status, Query, Response
```

Add the download endpoint after the retry endpoint (end of file):

```python
@router.get("/{request_id}/download", response_class=Response)
async def download_transcription(
    request_id: str,
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Download the transcription result as a plain-text file.
    Only available for completed requests that have result_text.
    """
    repo = TranscriptionRequestRepository(db)
    request = await repo.get_by_id_and_user(request_id, str(current_user.id))
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found or access denied"
        )
    if request.status != "completed" or not request.result_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No transcription result available for download"
        )
    filename = f"transcription-{str(request_id)[:8]}.txt"
    return Response(
        content=request.result_text,
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
```

**Important:** The route ordering matters. The download endpoint `@router.get("/{request_id}/download")` must NOT conflict with `@router.get("/{request_id}")`. FastAPI/Starlette routes are evaluated in definition order, so `download` must be defined BEFORE the generic `/{request_id}` get route, or it will never match. Add it immediately after the retry endpoint (which is already after `/{request_id}`), OR move it before `GET /{request_id}`.

Looking at the current route order in `requests.py`:
1. `POST /` (submit)
2. `GET /{request_id}` (get by ID)
3. `GET /` (list)
4. `POST /{request_id}/retry`

The `/{request_id}/download` path must come before `GET /{request_id}` or it will be shadowed. So we need to insert it before line 55 (the `GET /{request_id}` route). Actually, since `/{request_id}/download` is a different path, FastAPI's routing should handle it correctly regardless of order, because `/{request_id}/download` has a more specific second path segment. But to be safe, let's insert it before the `GET /{request_id}` route.

Wait, actually in FastAPI/Starlette, path parameters match any single path segment. So `/{request_id}` would match `/abc` but not `/abc/download` (because that's two segments). Actually no — `/{request_id}` matches exactly one path segment. So `/{request_id}/download` would not be matched by `/{request_id}`. The routing should work correctly regardless of order. But to be safe and clear, we'll add it after the retry endpoint.

Actually, let me reconsider. Looking at the FastAPI router, `GET /{request_id}` has path `/requests/{request_id}`. And `GET /{request_id}/download` would be path `/requests/{request_id}/download`. These are different paths (different number of segments), so there's no conflict. Order doesn't matter for these.

But wait — there IS a potential issue with `GET /{request_id}/retry` which is a POST on the same path as `GET /{request_id}/download`. The HTTP methods are different (POST vs GET), so that's fine too.

Actually, let me look at the routes more carefully:
- `POST /{request_id}/retry` — POST method, path: `/requests/{request_id}/retry`
- `GET /{request_id}/download` — GET method, path: `/requests/{request_id}/download`

These are different paths AND different methods, so no conflict. Good.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_request_download.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/api/v1/endpoints/requests.py tests/test_request_download.py
git commit -m "feat: add TXT download endpoint for transcription requests"
```

---

### Task 3: Add wavesurfer.js include to base.html

**Files:**
- Modify: `templates/base.html` (add script tag in `<head>`)

**Interfaces:**
- Consumes: `static/js/wavesurfer.min.js` (already vendored)
- Produces: `base.html` loads wavesurfer.js globally

- [ ] **Step 1: Modify base.html**

Add in `<head>` after the Bootstrap CSS `<link>` (after line 9 of base.html):
```html
<script src="/static/js/wavesurfer.min.js"></script>
```

- [ ] **Step 2: Commit**

```bash
git add templates/base.html
git commit -m "feat: load wavesurfer.js in base template"
```

---

### Task 4: Rebuild dashboard.html — tables, modal, and JavaScript

This is the largest task. It replaces the entire content and scripts blocks of the dashboard template with the design spec's table-based layout.

**Files:**
- Modify: `templates/dashboard.html` (full rewrite)
- Test: `tests/test_frontend_routes.py` (add tests)

**Dashboard layout (per design spec 3.1):**
- Upload section (drag & drop zone + progress bar) — preserved from existing code
- My Files table: Filename, Uploaded, Size, Actions (Download + Play)
- My Requests table: Status (badge), Stored Filename, Requested, Result (snippet), Actions (Retry, View Transcript, Export TXT for completed/failed)

**Audio modal** (per design spec 3.2 + Q2 decision):
- Play button on file rows opens modal
- Modal body: wavesurfer waveform container
- Modal footer: Play/Pause button, time display, Close button
- Audio loaded as blob with auth header → ObjectURL → wavesurfer load()
- `revokeObjectURL()` on modal close to prevent memory leaks

**Transcript modal** (per design spec 3.6):
- View Transcript button on completed request rows
- Fetches `GET /requests/{id}` → shows textarea with result_text
- Footer: Export TXT button (calls `GET /requests/{id}/download`), Close button

**Retry** (per design spec 3.3 + Q7 decision):
- Retry button on failed/completed request rows
- Optimistic: badge → "Pending" immediately, no confirmation dialog
- On success: success toast ("Retry submitted") + polling picks up the new request
- On failure: rollback badge + error toast

**Polling** (per design spec 3.4):
- `setInterval` every 3 seconds, only when pending/processing rows exist
- Page Visibility API: pause when tab hidden, fire immediately on visibility change

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_frontend_routes.py`:
```python
@pytest.mark.asyncio
async def test_dashboard_renders_tables(client, test_user, test_audio_file):
    """Test that the dashboard renders My Files and My Requests tables."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "Upload Audio File" in response.text
    assert "My Files" in response.text
    assert "My Requests" in response.text
    assert "wavesurfer.min.js" in response.text


@pytest.mark.asyncio
async def test_dashboard_includes_js_functions(client, test_user, test_audio_file):
    """Test that the dashboard includes all required JavaScript functions."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    for fn_name in ["loadFiles", "loadRequests", "renderFileTable", "renderRequestTable",
                    "openAudioModal", "closeAudioModal", "retryRequest", "viewTranscript",
                    "exportTxt", "showToast", "renderPagination", "updatePolling"]:
        assert fn_name in response.text, f"Missing JS function: {fn_name}"


@pytest.mark.asyncio
async def test_dashboard_has_search_filter_and_polling(client, test_user, test_audio_file):
    """Test that the dashboard includes search/filter controls and polling."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "search-files" in response.text
    assert "search-transcription" in response.text
    assert "filter-status" in response.text
    assert "setInterval" in response.text  # polling
    assert "visibilitychange" in response.text  # page visibility API


@pytest.mark.asyncio
async def test_dashboard_download_link_not_disabled(client, test_user, test_audio_file):
    """Test that download links are not disabled."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    # The old disabled link should not be present
    assert 'class="btn btn-outline-secondary btn-sm disabled"' not in response.text


@pytest.mark.asyncio
async def test_dashboard_has_audio_and_transcript_modals(client, test_user, test_audio_file):
    """Test that the dashboard includes audio and transcript modals."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/dashboard",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert "audioModal" in response.text
    assert "transcriptModal" in response.text
    assert "audio-waveform" in response.text
    assert "transcript-text" in response.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_frontend_routes.py -k "test_dashboard_renders_tables or test_dashboard_includes_js or test_dashboard_has_search or test_dashboard_download or test_dashboard_has_audio" -v`
Expected: FAIL

- [ ] **Step 3: Rewrite dashboard.html**

Replace the entire `{% block content %}` and `{% block scripts %}` in `templates/dashboard.html`.

**HTML (content block):**
```html
{% block content %}
<!-- Upload Section -->
<div class="row">
  <div class="col-md-8 offset-md-2">
    <h2 class="mb-4">Upload Audio File</h2>
    <div id="upload-zone" class="border border-dashed rounded p-4 mb-4 text-center">
      <p>Drag & drop your audio file here, or click to select</p>
      <input type="file" id="file-input" accept=".mp3,.wav,.m4a,.ogg,.flac" style="display: none;">
    </div>
    <div id="upload-progress" class="mb-3">
      <div class="progress">
        <div class="progress-bar progress-bar-striped progress-bar-animated" role="progressbar" style="width: 0%" id="progress-bar"></div>
      </div>
      <div id="progress-percent" class="mt-2"></div>
    </div>
    <div id="upload-result" class="mt-3"></div>
  </div>
</div>

<!-- My Files Table -->
<div class="row mt-5">
  <div class="col-md-8 offset-md-2">
    <h2 class="mb-4">My Files</h2>
    <div class="row mb-3">
      <div class="col-md-4">
        <input type="text" id="search-files" class="form-control" placeholder="Search files by filename...">
      </div>
      <div class="col-md-2">
        <button id="apply-file-search" class="btn btn-outline-primary">Apply</button>
      </div>
    </div>
    <div class="table-responsive">
      <table class="table table-striped" id="file-table">
        <thead><tr><th>Filename</th><th>Uploaded</th><th>Size</th><th>Actions</th></tr></thead>
        <tbody id="file-table-body"></tbody>
      </table>
    </div>
    <nav id="file-pagination"></nav>
  </div>
</div>

<!-- My Requests Table -->
<div class="row mt-5">
  <div class="col-md-8 offset-md-2">
    <h2 class="mb-4">My Requests</h2>
    <div class="row mb-3">
      <div class="col-md-4">
        <input type="text" id="search-transcription" class="form-control" placeholder="Search by filename or transcription text...">
      </div>
      <div class="col-md-3">
        <select id="filter-status" class="form-select">
          <option value="">All Statuses</option>
          <option value="pending">Pending</option>
          <option value="processing">Processing</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
        </select>
      </div>
      <div class="col-md-2">
        <button id="apply-filters" class="btn btn-outline-primary">Apply</button>
        <button id="reset-filters" class="btn btn-outline-secondary">Reset</button>
      </div>
    </div>
    <div class="table-responsive">
      <table class="table table-striped" id="request-table">
        <thead><tr><th>Status</th><th>Stored Filename</th><th>Requested</th><th>Result</th><th>Actions</th></tr></thead>
        <tbody id="request-table-body"></tbody>
      </table>
    </div>
    <nav id="request-pagination"></nav>
  </div>
</div>

<!-- Audio Playback Modal -->
<div class="modal fade" id="audioModal" tabindex="-1" aria-hidden="true">
  <div class="modal-dialog modal-lg"><div class="modal-content">
    <div class="modal-header">
      <h5 class="modal-title">Audio Player</h5>
      <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
    </div>
    <div class="modal-body">
      <div id="audio-waveform"></div>
      <div id="audio-error" class="text-danger mt-2" style="display:none;"></div>
    </div>
    <div class="modal-footer">
      <button id="audio-play-pause" class="btn btn-primary">Play</button>
      <span id="audio-time" class="text-muted small">0:00 / 0:00</span>
      <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
    </div>
  </div></div>
</div>

<!-- Transcript Modal -->
<div class="modal fade" id="transcriptModal" tabindex="-1" aria-hidden="true">
  <div class="modal-dialog"><div class="modal-content">
    <div class="modal-header">
      <h5 class="modal-title">Transcript</h5>
      <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
    </div>
    <div class="modal-body">
      <textarea id="transcript-text" class="form-control" rows="10" readonly></textarea>
    </div>
    <div class="modal-footer">
      <button id="transcript-export" class="btn btn-success">Export TXT</button>
      <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
    </div>
  </div></div>
</div>
{% endblock %}
```

**JavaScript (scripts block):**

```javascript
{% block scripts %}
<script>
  const token = localStorage.getItem('access_token');
  const apiBase = '/api/v1';

  // === Status badge classes ===
  const STATUS_BADGE_CLASS = {
      pending: 'bg-secondary',
      processing: 'bg-info',
      completed: 'bg-success',
      failed: 'bg-danger'
  };

  function authHeaders() {
      return { 'Authorization': 'Bearer ' + token };
  }

  function showResult(message, type) {
      const el = document.getElementById('upload-result');
      el.innerHTML = '<div class="alert alert-' + type + ' alert-dismissible fade show" role="alert">'
                     + message
                     + '<button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>'
                     + '</div>';
      setTimeout(function() { el.innerHTML = ''; }, 5000);
  }

  function showToast(message, type) {
      showResult(message, type);
  }

  function formatFileSize(bytes) {
      return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
  }

  function formatDate(isoString) {
      return new Date(isoString).toLocaleString();
  }

  function formatTime(seconds) {
      const m = Math.floor(seconds / 60);
      const s = Math.floor(seconds % 60);
      return m + ':' + s.toString().padStart(2, '0');
  }

  // === Upload Section ===

  const uploadZone = document.getElementById('upload-zone');
  const fileInput = document.getElementById('file-input');
  const progressBar = document.getElementById('progress-bar');
  const progressPercent = document.getElementById('progress-percent');
  const uploadResult = document.getElementById('upload-result');

  uploadZone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', (e) => {
      if (e.target.files.length > 0) uploadFile(e.target.files[0]);
  });
  uploadZone.addEventListener('dragover', (e) => {
      e.preventDefault(); uploadZone.classList.add('border-primary');
  });
  uploadZone.addEventListener('dragleave', (e) => {
      e.preventDefault(); uploadZone.classList.remove('border-primary');
  });
  uploadZone.addEventListener('drop', (e) => {
      e.preventDefault(); uploadZone.classList.remove('border-primary');
      if (e.dataTransfer.files.length > 0) uploadFile(e.dataTransfer.files[0]);
  });

  function uploadFile(file) {
      const allowedExtensions = ['.mp3', '.wav', '.m4a', '.ogg', '.flac'];
      const fileExt = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
      if (!allowedExtensions.includes(fileExt)) {
          showResult('Invalid file type. Only audio files are allowed.', 'danger');
          return;
      }

      progressBar.style.width = '0%';
      progressPercent.textContent = '';
      uploadResult.textContent = '';
      uploadZone.classList.add('border-primary');

      const formData = new FormData();
      formData.append('file', file);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', apiBase + '/uploads/upload', true);
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);

      xhr.upload.onprogress = function(e) {
          if (e.lengthComputable) {
              const pct = (e.loaded / e.total) * 100;
              progressBar.style.width = pct + '%';
              progressPercent.textContent = Math.round(pct) + '%';
          }
      };

      xhr.onload = function() {
          uploadZone.classList.remove('border-primary');
          if (xhr.status >= 200 && xhr.status < 300) {
              const response = JSON.parse(xhr.responseText);
              showResult('File uploaded successfully: ' + response.filename, 'success');
              fileInput.value = '';
              loadFiles();
          } else {
              let errorMsg = 'Upload failed';
              try {
                  const errorData = JSON.parse(xhr.responseText);
                  errorMsg = 'Upload failed: ' + (errorData.detail || errorMsg);
              } catch (e) { /* keep default */ }
              showResult(errorMsg, 'danger');
          }
      };

      xhr.onerror = function() {
          uploadZone.classList.remove('border-primary');
          showResult('Upload error: network issue', 'danger');
      };

      xhr.send(formData);
  }

  // === File Table ===

  let fileState = { search: '', page: 1, size: 10 };

  function loadFiles(search, page, size) {
      search = search || '';
      page = page || fileState.page;
      size = size || fileState.size;
      fileState.search = search;
      fileState.page = page;
      fileState.size = size;

      const params = new URLSearchParams();
      if (search) params.set('search', search);
      params.set('page', page);
      params.set('size', size);

      const xhr = new XMLHttpRequest();
      xhr.open('GET', apiBase + '/uploads/files?' + params.toString());
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              const data = JSON.parse(xhr.responseText);
              renderFileTable(data);
          } else {
              document.getElementById('file-table-body').innerHTML =
                  '<tr><td colspan="4" class="text-danger text-center">Failed to load files</td></tr>';
          }
      };
      xhr.onerror = function() {
          document.getElementById('file-table-body').innerHTML =
              '<tr><td colspan="4" class="text-danger text-center">Error loading files</td></tr>';
      };
      xhr.send();
  }

  function renderFileTable(data) {
      const tbody = document.getElementById('file-table-body');
      if (data.items.length === 0) {
          tbody.innerHTML = '<tr><td colspan="4" class="text-muted text-center">No files uploaded yet.</td></tr>';
      } else {
          tbody.innerHTML = data.items.map(function(file) {
              return '<tr>'
                   + '<td>' + file.filename + '</td>'
                   + '<td>' + formatDate(file.uploaded_at) + '</td>'
                   + '<td>' + formatFileSize(file.file_size) + '</td>'
                   + '<td>'
                   + '<a href="' + apiBase + '/uploads/files/' + file.id + '/download" class="btn btn-outline-primary btn-sm" target="_blank">Download</a>'
                   + '<button class="btn btn-outline-secondary btn-sm" onclick="openAudioModal(' + file.id + ')">Play</button>'
                   + '</td>'
                   + '</tr>';
          }).join('');
      }
      renderPagination('file-pagination', data.page, data.pages, function(p) {
          loadFiles(fileState.search, p, fileState.size);
      });
  }

  // === Request Table ===

  let requestState = { search: '', status: '', page: 1, size: 10 };

  function loadRequests(search, status, page, size) {
      search = search || '';
      status = status || '';
      page = page || requestState.page;
      size = size || requestState.size;
      requestState.search = search;
      requestState.status = status;
      requestState.page = page;
      requestState.size = size;

      const params = new URLSearchParams();
      if (search) params.set('search', search);
      if (status) params.set('status', status);
      params.set('page', page);
      params.set('size', size);

      const xhr = new XMLHttpRequest();
      xhr.open('GET', apiBase + '/requests/?' + params.toString());
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              const data = JSON.parse(xhr.responseText);
              renderRequestTable(data);
          } else {
              document.getElementById('request-table-body').innerHTML =
                  '<tr><td colspan="5" class="text-danger text-center">Failed to load requests</td></tr>';
          }
      };
      xhr.onerror = function() {
          document.getElementById('request-table-body').innerHTML =
              '<tr><td colspan="5" class="text-danger text-center">Error loading requests</td></tr>';
      };
      xhr.send();
  }

  function renderRequestTable(data) {
      const tbody = document.getElementById('request-table-body');
      if (data.items.length === 0) {
          tbody.innerHTML = '<tr><td colspan="5" class="text-muted text-center">No transcription requests yet.</td></tr>';
      } else {
          tbody.innerHTML = data.items.map(function(req) {
              const createdAt = formatDate(req.created_at);
              const badgeClass = STATUS_BADGE_CLASS[req.status] || 'bg-secondary';
              const badgeText = req.status.charAt(0).toUpperCase() + req.status.slice(1);
              const resultPreview = req.result_text
                  ? req.result_text.substring(0, 80) + (req.result_text.length > 80 ? '...' : '')
                  : '';
              const errorDisplay = req.error_message
                  ? '<span class="text-danger small">' + req.error_message + '</span>'
                  : '';
              const displayText = resultPreview || errorDisplay || '<span class="text-muted">-</span>';

              // Action buttons: Retry for failed/completed, View Transcript + Export TXT for completed
              let actions = '';
              if (req.status === 'failed' || req.status === 'completed') {
                  actions += '<button class="btn btn-outline-warning btn-sm" onclick="retryRequest(\'' + req.id + '\')">Retry</button> ';
              }
              if (req.status === 'completed') {
                  actions += '<button class="btn btn-outline-success btn-sm" onclick="viewTranscript(\'' + req.id + '\')">View Transcript</button> ';
                  actions += '<button class="btn btn-outline-secondary btn-sm" onclick="exportTxt(\'' + req.id + '\')">Export TXT</button>';
              }

              return '<tr id="request-row-' + req.id + '">'
                   + '<td><span class="badge ' + badgeClass + '">' + badgeText + '</span></td>'
                   + '<td>' + (req.stored_filename || '') + '</td>'
                   + '<td>' + createdAt + '</td>'
                   + '<td class="text-truncate" style="max-width:200px;">' + displayText + '</td>'
                   + '<td>' + actions + '</td>'
                   + '</tr>';
          }).join('');
      }
      renderPagination('request-pagination', data.page, data.pages, function(p) {
          loadRequests(requestState.search, requestState.status, p, requestState.size);
      });
      updatePolling();
  }

  // === Pagination Helper ===

  function renderPagination(containerId, currentPage, totalPages, onPageClick) {
      const container = document.getElementById(containerId);
      if (totalPages <= 1) { container.innerHTML = ''; return; }

      let html = '<nav><ul class="pagination justify-content-center">';
      const maxVisible = 5;
      let start = Math.max(1, currentPage - Math.floor(maxVisible / 2));
      let end = Math.min(totalPages, start + maxVisible - 1);
      if (end - start < maxVisible - 1) start = Math.max(1, end - maxVisible + 1);

      for (let p = start; p <= end; p++) {
          html += '<li class="page-item ' + (p === currentPage ? 'active' : '') + '">'
                + '<a class="page-link" href="#" onclick="event.preventDefault(); ' + onPageClick.toString().replace('p', p) + 'return false;">' + p + '</a>'
                + '</li>';
      }
      html += '</ul></nav>';
      container.innerHTML = html;
  }

  // === Audio Playback (Modal) ===

  let currentWavesurfer = null;
  let audioBlobUrl = null;
  let currentAudioFileId = null;

  function openAudioModal(fileId) {
      currentAudioFileId = fileId;
      stopCurrentPlayer();

      const modalEl = document.getElementById('audioModal');
      const modal = new bootstrap.Modal(modalEl);

      document.getElementById('audio-waveform').innerHTML = '<p class="text-muted">Loading audio...</p>';
      document.getElementById('audio-error').style.display = 'none';
      document.getElementById('audio-time').textContent = '0:00 / 0:00';

      modal.show();

      // Fetch audio as blob with auth
      const xhr = new XMLHttpRequest();
      xhr.open('GET', apiBase + '/uploads/files/' + fileId + '/download');
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);
      xhr.responseType = 'blob';

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              const blob = xhr.response;
              audioBlobUrl = URL.createObjectURL(blob);
              initWavesurfer(audioBlobUrl);
          } else {
              document.getElementById('audio-waveform').innerHTML = '';
              document.getElementById('audio-error').textContent = 'Failed to load audio file.';
              document.getElementById('audio-error').style.display = 'block';
          }
      };

      xhr.onerror = function() {
          document.getElementById('audio-error').textContent = 'Network error loading audio.';
          document.getElementById('audio-error').style.display = 'block';
      };

      xhr.send();
  }

  function initWavesurfer(url) {
      const waveformEl = document.getElementById('audio-waveform');
      waveformEl.innerHTML = '';

      currentWavesurfer = WaveSurfer.create({
          container: waveformEl,
          waveColor: '#495057',
          progressColor: '#0d6efd',
          cursorWidth: 1,
          backend: 'MediaElement',
          interact: true,
          normalize: true,
          height: 60,
          partialRender: true
      });

      currentWavesurfer.load(url);

      currentWavesurfer.on('ready', function() {
          waveformEl.innerHTML = '';
          currentWavesurfer.load(url);
      });

      // Re-render: wavesurfer creates its own canvas, so we need to ensure controls are below
      currentWavesurfer.on('ready', function() {
          const footer = document.querySelector('#audioModal .modal-footer');
          // Play/pause already wired, just ensure time updates
      });

      currentWavesurfer.on('audioprocess', function(time) {
          if (currentWavesurfer) {
              const cur = formatTime(currentWavesurfer.getCurrentTime());
              const dur = formatTime(currentWavesurfer.getDuration());
              document.getElementById('audio-time').textContent = cur + ' / ' + dur;
          }
      });

      currentWavesurfer.on('error', function(err) {
          document.getElementById('audio-error').textContent = 'Audio playback error: ' + err;
          document.getElementById('audio-error').style.display = 'block';
      });
  }

  function closeAudioModal() {
      stopCurrentPlayer();
      const modalEl = document.getElementById('audioModal');
      const modal = bootstrap.Modal.getInstance(modalEl);
      if (modal) modal.hide();
  }

  function stopCurrentPlayer() {
      if (currentWavesurfer) {
          currentWavesurfer.stop();
          currentWavesurfer = null;
      }
      if (audioBlobUrl) {
          URL.revokeObjectURL(audioBlobUrl);
          audioBlobUrl = null;
      }
      currentAudioFileId = null;
  }

  function playAudio(fileId) {
      openAudioModal(fileId);
  }

  // Wire up play button in audio modal footer
  document.getElementById('audio-play-pause').addEventListener('click', function() {
      if (currentWavesurfer) {
          currentWavesurfer.playPause();
          const isPlaying = currentWavesurfer.isPlaying();
          this.textContent = isPlaying ? 'Pause' : 'Play';
      }
  });

  // Wire up modal close button to stop player
  document.getElementById('audioModal').addEventListener('hidden.bs.modal', function() {
      stopCurrentPlayer();
  });

  // === Retry ===

  function retryRequest(requestId) {
      const row = document.getElementById('request-row-' + requestId);
      const badge = row ? row.querySelector('.badge') : null;
      const originalHtml = badge ? badge.innerHTML : '';
      const originalClass = badge ? badge.className : '';

      // Optimistic: update badge to "Pending" immediately
      if (badge) {
          badge.className = 'badge bg-secondary';
          badge.textContent = 'Pending';
      }

      const xhr = new XMLHttpRequest();
      xhr.open('POST', apiBase + '/requests/' + requestId + '/retry');
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              showToast('Retry submitted! A new request has been created.', 'success');
              // Re-render current page to see the new request
              loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
          } else {
              // Rollback badge
              if (badge) {
                  badge.className = originalClass;
                  badge.innerHTML = originalHtml;
              }
              let errorMsg = 'Retry failed';
              try {
                  const errorData = JSON.parse(xhr.responseText);
                  errorMsg = errorData.detail || errorMsg;
              } catch (e) { /* keep default */ }
              showToast('Error: ' + errorMsg, 'danger');
          }
      };

      xhr.onerror = function() {
          if (badge) {
              badge.className = originalClass;
              badge.innerHTML = originalHtml;
          }
          showToast('Network error during retry', 'danger');
      };

      xhr.send();
  }

  // === Transcript Modal ===

  let currentTranscriptRequest = null;

  function viewTranscript(requestId) {
      const xhr = new XMLHttpRequest();
      xhr.open('GET', apiBase + '/requests/' + requestId);
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              const req = JSON.parse(xhr.responseText);
              currentTranscriptRequest = req;
              document.getElementById('transcript-text').value = req.result_text || '';
              const modalEl = document.getElementById('transcriptModal');
              const modal = new bootstrap.Modal(modalEl);
              modal.show();
          } else {
              showToast('Failed to load transcript', 'danger');
          }
      };
      xhr.onerror = function() {
          showToast('Error loading transcript', 'danger');
      };
      xhr.send();
  }

  function exportTxt() {
      if (!currentTranscriptRequest) {
          showToast('No transcript available for export', 'warning');
          return;
      }
      // Use the server-side download endpoint
      const link = document.createElement('a');
      link.href = apiBase + '/requests/' + currentTranscriptRequest.id + '/download';
      link.download = 'transcription-' + currentTranscriptRequest.id.substring(0, 8) + '.txt';
      link.target = '_blank';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
  }

  // === Row-level export (for completed request rows) ===

  function exportTxtFromRow(requestId) {
      const xhr = new XMLHttpRequest();
      xhr.open('GET', apiBase + '/requests/' + requestId);
      xhr.setRequestHeader('Authorization', 'Bearer ' + token);
      xhr.responseType = 'blob';

      xhr.onload = function() {
          if (xhr.status >= 200 && xhr.status < 300) {
              const blob = new Blob([xhr.response], { type: 'text/plain' });
              const url = URL.createObjectURL(blob);
              const a = document.createElement('a');
              a.href = url;
              a.download = 'transcription-' + requestId.substring(0, 8) + '.txt';
              document.body.appendChild(a);
              a.click();
              document.body.removeChild(a);
              URL.revokeObjectURL(url);
          } else {
              showToast('Export failed', 'danger');
          }
      };
      xhr.onerror = function() {
          showToast('Network error during export', 'danger');
      };
      xhr.send();
  }

  // === Polling ===

  let pollInterval = null;

  function updatePolling() {
      const rows = document.querySelectorAll('#request-table-body tr');
      let needsPolling = false;
      rows.forEach(function(row) {
          const badge = row.querySelector('.badge');
          if (badge) {
              const text = badge.textContent.toLowerCase();
              if (text.includes('pending') || text.includes('processing')) {
                  needsPolling = true;
              }
          }
      });

      if (needsPolling && !pollInterval) {
          pollInterval = setInterval(pollRequests, 3000);
      } else if (!needsPolling && pollInterval) {
          clearInterval(pollInterval);
          pollInterval = null;
      }
  }

  function pollRequests() {
      if (document.hidden) return;
      loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
  }

  document.addEventListener('visibilitychange', function() {
      if (!document.hidden && pollInterval) {
          pollRequests();
      }
  });

  // === Filter Controls ===

  document.getElementById('apply-file-search').addEventListener('click', function() {
      loadFiles(document.getElementById('search-files').value.trim(), 1, 10);
  });

  document.getElementById('apply-filters').addEventListener('click', function() {
      loadRequests(
          document.getElementById('search-transcription').value.trim(),
          document.getElementById('filter-status').value,
          1, 10
      );
  });

  document.getElementById('reset-filters').addEventListener('click', function() {
      document.getElementById('search-transcription').value = '';
      document.getElementById('filter-status').value = '';
      loadRequests('', '', 1, 10);
  });

  document.getElementById('transcript-export').addEventListener('click', exportTxt);

  // === Initialize ===

  document.addEventListener('DOMContentLoaded', function() {
      loadFiles();
      loadRequests();
  });
</script>
{% endblock %}
```

**Important note about `renderPagination`:** The `onPageClick.toString().replace('p', p)` approach is fragile — it could match 'p' in other contexts. A cleaner approach is to use a data attribute or a closure. Let me fix this in the implementation. For the plan, I'll note the closure approach:

```javascript
// Better: use a closure for pagination
function renderPagination(containerId, currentPage, totalPages, onPageClick) {
    const container = document.getElementById(containerId);
    if (totalPages <= 1) { container.innerHTML = ''; return; }

    let html = '<nav><ul class="pagination justify-content-center">';
    const maxVisible = 5;
    let start = Math.max(1, currentPage - Math.floor(maxVisible / 2));
    let end = Math.min(totalPages, start + maxVisible - 1);
    if (end - start < maxVisible - 1) start = Math.max(1, end - maxVisible + 1);

    for (let p = start; p <= end; p++) {
        html += '<li class="page-item ' + (p === currentPage ? 'active' : '') + '">'
              + '<a class="page-link" href="#" data-page="' + p + '">' + p + '</a>'
              + '</li>';
    }
    html += '</ul></nav>';
    container.innerHTML = html;

    // Wire up click handlers
    container.querySelectorAll('.page-link').forEach(function(link) {
        link.addEventListener('click', function(e) {
            e.preventDefault();
            const pageNum = parseInt(this.getAttribute('data-page'));
            onPageClick(pageNum);
        });
    });
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_frontend_routes.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add templates/dashboard.html templates/base.html tests/test_frontend_routes.py
git commit -m "feat: rebuild dashboard with Milestone 4 UI (tables, modal playback, retry, export)"
```

---

### Task 5: Fix login/register navigation (Task 4 from issues doc)

**Files:**
- Modify: `templates/auth/login.html`, `templates/auth/register.html`

- [ ] **Step 1: Write failing tests**
```python
@pytest.mark.asyncio
async def test_login_page_has_navigation():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/login")
    assert response.status_code == 200
    assert "window.location.href" in response.text
    assert "alert('Redirect to register page')" not in response.text


@pytest.mark.asyncio
async def test_register_page_has_navigation():
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/register")
    assert response.status_code == 200
    assert "window.location.href" in response.text
    assert "alert('Redirect to login page')" not in response.text
```

- [ ] **Step 2: Fix the links**

In `login.html` line 65-70: replace `alert('Redirect to register page')` with `window.location.href = '/register'`.
In `register.html` lines 64-69: replace `alert('Redirect to login page')` with `window.location.href = '/login'`.

- [ ] **Step 3: Run tests to verify**

- [ ] **Step 4: Commit**

```bash
git commit -am "fix: navigation links in login/register templates"
```

---

### Task 6: Run full test suite & manual verification

- [ ] Run `pytest -v` — all tests pass
- [ ] Manual verification checklist:
  - Dashboard renders with My Files table and My Requests table
  - File rows have Download + Play buttons; Play opens audio modal with wavesurfer waveform
  - Request rows have Retry (for failed/completed) + View Transcript and Export TXT (for completed)
  - Search/filter controls work
  - Status polling updates badges for pending/processing requests
  - Retry shows optimistic badge + success/error toast
  - View Transcript opens modal with result_text
  - Export TXT downloads text file
  - Login ↔ Register navigation works via `window.location.href`

---

## Verification Summary

| Task | Verify |
|------|--------|
| stored_filename schema | `TranscriptionRequestRead` includes `stored_filename: str` |
| Export endpoint | `GET /requests/{id}/download` returns 200 + text/plain + attachment |
| wavesurfer include | `base.html` loads `/static/js/wavesurfer.min.js` |
| Dashboard tables | HTML contains "My Files" and "My Requests" tables |
| JS functions | `loadFiles`, `loadRequests`, `renderFileTable`, `renderRequestTable`, `openAudioModal`, `closeAudioModal`, `retryRequest`, `viewTranscript`, `exportTxt`, `showToast`, `renderPagination`, `updatePolling` |
| Search/filter | `search-files`, `search-transcription`, `filter-status`, `apply-filters` IDs present |
| Polling | `setInterval` + `visibilitychange` listener present |
| Download links | Not disabled (old `disabled` class + `href="#"` removed) |
| Audio modal | `audioModal`, `audio-waveform`, `openAudioModal` present |
| Transcript modal | `transcriptModal`, `transcript-text`, `viewTranscript` present |
| Export TXT both places | Row-level Export + modal Export TXT button present |
| Login/register nav | `window.location.href` replaces `alert()` calls |
| All tests pass | `pytest tests/ -v` green |

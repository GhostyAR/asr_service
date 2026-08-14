# Task 10: Transcription Submission UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a "Submit Transcription" button to each file row in the dashboard's "My Files" table, wired to a `submitTranscriptionRequest(fileId)` JavaScript function that POSTs to `/api/v1/requests/`, with button disabling (spinner) during submission, success/error toast, and requests table refresh.

**Architecture:** The changes are entirely frontend — a single template file (`dashboard.html`) — following the exact JS patterns already established in the file (XMLHttpRequest + authHeaders + showToast). No backend or API changes are needed since `POST /api/v1/requests/` already works correctly (verified via curl and `test_request_submit.py`).

**Tech Stack:** Vanilla ES6+ JavaScript, XMLHttpRequest (matching existing patterns), Bootstrap 5 (toasts + spinner), Jinja2 template

## Global Constraints

- Tests must be run inside Docker: `docker compose exec backend pytest` (never locally per CLAUDE.md:80)
- After running tests, restart the container before any further actions (CLAUDE.md:84)
- All DB access is async SQLAlchemy — no sync sessions (CLAUDE.md architecture decision)
- PEP 8 + full type hints on Python code; match existing vanilla JS patterns in dashboard.html
- Minimum code that solves the problem; no speculative abstractions
- Never run pytest on the local machine (CLAUDE.md:80)

---

### Task 1: Add test for "Submit Transcription" button presence in dashboard HTML

**Files:**
- Modify: `tests/test_frontend_routes.py:86-101` (extend `test_dashboard_includes_js_functions`)
- Modify: `tests/test_frontend_routes.py` (add new test `test_dashboard_has_submit_transcription_button`)

**Interfaces:**
- Consumes: Existing test pattern (login → GET /dashboard → assert JS function names / button text present). Fixtures: `client`, `test_user`, `test_audio_file` from `conftest.py`
- Produces: Updated test that asserts `submitTranscriptionRequest` is in the JS function list, and a new test asserting "Submit Transcription" button text is in the rendered HTML

- [ ] **Step 1: Write the failing test**

In `test_frontend_routes.py`, modify `test_dashboard_includes_js_functions` to add `"submitTranscriptionRequest"` to the `fn_name` list (line 98-101):

```python
for fn_name in ["loadFiles", "loadRequests", "renderFileTable", "renderRequestTable",
                "openAudioModal", "closeAudioModal", "retryRequest", "viewTranscript",
                "exportTxt", "showToast", "renderPagination", "updatePolling",
                "submitTranscriptionRequest"]:
```

Then add a new test after `test_dashboard_download_link_not_disabled` (after line 138):

```python
@pytest.mark.asyncio
async def test_dashboard_has_submit_transcription_button(client, test_user, test_audio_file):
    """Test that the dashboard includes a Submit Transcription button in file rows."""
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
    assert "Submit Transcription" in response.text
    assert "submitTranscriptionRequest" in response.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker compose exec backend pytest tests/test_frontend_routes.py::test_dashboard_has_submit_transcription_button tests/test_frontend_routes.py::test_dashboard_includes_js_functions -v`
Expected: FAIL — `AssertionError: assert 'Submit Transcription' in response.text` and `AssertionError: assert 'submitTranscriptionRequest' not in response.text`

- [ ] **Step 3: Restart the container**

Run: `docker compose restart backend`
(CLAUDE.md:84 — always restart after test runs)

---

### Task 2: Add `submitTranscriptionRequest()` JavaScript function and button to dashboard.html

**Files:**
- Modify: `templates/dashboard.html:300-320` (extend `renderFileTable` Actions cell + colspan)
- Test: `templates/dashboard.html` (JS function in `<script>` block)

**Interfaces:**
- Consumes: `apiBase` (global), `token` (global), `authHeaders()` function (line 142), `showToast(message, type)` function (line 169), `loadRequests()` function (line 326), `requestState` (line 324), endpoint `POST /api/v1/requests/`
- Produces: `submitTranscriptionRequest(fileId)` — POST to `/api/v1/requests/` with JSON body `{"audio_file_id": fileId}`, disables button with spinner during submission, shows success/error toast, refreshes requests table on success

- [ ] **Step 1: Write the failing test**

(Already done in Task 1)

- [ ] **Step 2: Add the "Submit Transcription" button to `renderFileTable`**

Modify the `renderFileTable` function's Actions cell. Current (line 310-313):

```javascript
          + '<td>'
          + '<a href="' + apiBase + '/uploads/files/' + file.id + '/download" class="btn btn-outline-primary btn-sm" target="_blank">Download</a>'
          + '<button class="btn btn-outline-secondary btn-sm" onclick="openAudioModal(\'' + file.id + '\')">Play</button>'
          + '</td>'
```

New (button order: Play → Submit Transcription → Download, matching user's confirmed preference):

```javascript
          + '<td>'
          + '<button class="btn btn-outline-secondary btn-sm" onclick="openAudioModal(\'' + file.id + '\')">Play</button>'
          + '<button class="btn btn-outline-success btn-sm" onclick="submitTranscriptionRequest(\'' + file.id + '\')">Submit Transcription</button>'
          + '<a href="' + apiBase + '/uploads/files/' + file.id + '/download" class="btn btn-outline-primary btn-sm" target="_blank">Download</a>'
          + '</td>'
```

No colspan change needed — the button goes in the existing 4-column "Actions" cell.

- [ ] **Step 2 (revised): Add row IDs + submitTranscriptionRequest function**

Modify `renderFileTable` to add `id` attribute to each file row, and include the button:

```javascript
  // === Transcription Submission (file rows) ===

  function submitTranscriptionRequest(fileId) {
    // Find the submit button for this file — we use event delegation via onclick
    // instead since the button is recreated on each renderFileTable call.
    // We disable the entire Actions cell's buttons to prevent double-submission.
    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiBase + '/requests/');
    xhr.setRequestHeader('Content-Type', 'application/json');
    if (token) xhr.setRequestHeader('Authorization', 'Bearer ' + token);

    // Find the button by its onclick handler — match by fileId in the onclick string
    const rows = document.querySelectorAll('#file-table-body tr');
    let submitBtn = null;
    if (token) {
      rows.forEach(function(row) {
        const btn = row.querySelector('button[onclick*="submitTranscriptionRequest"]');
        if (btn && btn.onclick && btn.onclick.toString().indexOf(fileId) !== -1) {
          submitBtn = btn;
        }
      });
    }

    const originalHtml = submitBtn ? submitBtn.innerHTML : '';
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Submitting...';
    }

    xhr.onload = function() {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = originalHtml;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        showToast('Transcription request submitted successfully!', 'success');
        loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
      } else {
        let errorMsg = 'Failed to submit transcription request';
        try {
          const errorData = JSON.parse(xhr.responseText);
          errorMsg = errorData.detail || errorMsg;
        } catch (e) { /* keep default */ }
        showToast('Error: ' + errorMsg, 'danger');
      }
    };

    xhr.onerror = function() {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = originalHtml;
      }
      showToast('Network error submitting transcription request', 'danger');
    };

    xhr.send(JSON.stringify({ audio_file_id: fileId }));
  }
```

Wait — the button lookup approach above is fragile. Let me simplify to match the existing `retryRequest()` pattern more closely. The retry function uses `getElementById('request-row-' + requestId)` to find the row. For file rows, there's no ID. Let me use a simpler approach — pass a reference to the button itself, or use a data attribute.

Actually, looking at the existing patterns more carefully: `openAudioModal(\'' + file.id + '\')` passes just the fileId. The `retryRequest(requestId)` also passes just the ID and finds the row by ID. But file rows don't have IDs.

The simplest approach that matches the codebase style: just pass the fileId and don't try to restore the button state by lookup. Instead, we can use a simpler approach — store the button reference via a self-referencing onclick pattern, or just accept a simpler implementation.

Let me revise: use an inline approach where we find the button through the event. Actually, the simplest pattern matching `retryRequest` would be to add an ID to the file row. But that changes the row structure.

Actually, the simplest correct approach: add an `id` attribute to each file row (like request rows already have `id="request-row-' + req.id + '"`). Then we can find the submit button within that row.

Let me revise the plan to include adding `id="file-row-' + file.id + '"` to each file row, then find the button via that row ID, matching the retryRequest pattern exactly.

- [ ] **Step 3 (revised): Add row IDs + submitTranscriptionRequest function**

Modify `renderFileTable` to add `id` attribute to each row, and include the button:

```javascript
      tbody.innerHTML = data.items.map(function(file) {
        return '<tr id="file-row-' + file.id + '">'
          + '<td>' + file.filename + '</td>'
          + '<td>' + formatDate(file.uploaded_at) + '</td>'
          + '<td>' + formatFileSize(file.file_size) + '</td>'
          + '<td>'
          + '<button class="btn btn-outline-secondary btn-sm" onclick="openAudioModal(\'' + file.id + '\')">Play</button>'
          + '<button class="btn btn-outline-success btn-sm" onclick="submitTranscriptionRequest(\'' + file.id + '\')">Submit Transcription</button>'
          + '<a href="' + apiBase + '/uploads/files/' + file.id + '/download" class="btn btn-outline-primary btn-sm" target="_blank">Download</a>'
          + '</td>'
          + '</tr>';
      }).join('');
```

Then add the `submitTranscriptionRequest` function after `renderFileTable`:

```javascript
  // === Transcription Submission (file rows) ===

  function submitTranscriptionRequest(fileId) {
    const row = document.getElementById('file-row-' + fileId);
    const submitBtn = row ? row.querySelector('button[onclick*="submitTranscriptionRequest"]') : null;
    const originalHtml = submitBtn ? submitBtn.innerHTML : '';

    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Submitting...';
    }

    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiBase + '/requests/');
    xhr.setRequestHeader('Content-Type', 'application/json');
    if (token) xhr.setRequestHeader('Authorization', 'Bearer ' + token);

    xhr.onload = function() {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = originalHtml;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        showToast('Transcription request submitted successfully!', 'success');
        loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
      } else {
        let errorMsg = 'Failed to submit transcription request';
        try {
          const errorData = JSON.parse(xhr.responseText);
          errorMsg = errorData.detail || errorMsg;
        } catch (e) { /* keep default */ }
        showToast('Error: ' + errorMsg, 'danger');
      }
    };

    xhr.onerror = function() {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.innerHTML = originalHtml;
      }
      showToast('Network error submitting transcription request', 'danger');
    };

    xhr.send(JSON.stringify({ audio_file_id: fileId }));
  }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `docker compose exec backend pytest tests/test_frontend_routes.py -v`
Expected: All tests PASS (including the new test)

- [ ] **Step 5: Restart the container**

Run: `docker compose restart backend`

---

### Task 3: Add Playwright MCP test for Submit Transcription button

**Files:**
- Create: `tests/test_dashboard_transcribe_playwright.py` (new file)
- Test: Playwright MCP server + CLI

**Interfaces:**
- Consumes: Playwright MCP browser, `client` fixture pattern from `conftest.py`
- Produces: End-to-end test verifying: (1) dashboard renders "Submit Transcription" button, (2) clicking it shows spinner + disables button, (3) on success, requests table refreshes and toast appears
- Note: This test uses the Playwright MCP server (as used in the original frontend-test-issues documentation), not pytest

- [ ] **Step 1: Write the Playwright test steps**

Document the Playwright MCP test procedure (this is a manual/interactive test, matching the methodology in `frontend-test-issues_v2.md`):

**Playwright Test Procedure** (documented as test steps):

1. Navigate to `http://localhost:8000/register` via Playwright MCP browser
2. Register a new user (email + password)
3. Navigate to `http://localhost:8000/login` and login
4. Wait for redirect to `/dashboard`
5. Set auth header: `context.setExtraHTTPHeaders({ 'Authorization': 'Bearer <token>' })` — but since login sets localStorage, just navigate to `/dashboard` (the JS reads token from localStorage)
6. On the dashboard page, verify "Submit Transcription" button is visible in file rows
7. Upload an audio file if no files exist (drag-drop into upload zone or click to select)
8. Wait for file to appear in "My Files" table
9. Click the "Submit Transcription" button
10. Verify the button shows spinner + "Submitting..." text and is disabled
11. Wait 2-3 seconds (background task processes)
12. Verify a success toast appears: "Transcription request submitted successfully!"
13. Verify the "My Requests" table now shows the new pending request
14. Verify the button is re-enabled with original "Submit Transcription" text

- [ ] **Step 2: Execute Playwright test manually**

Use the Playwright MCP server to execute steps 1-14 above.

- [ ] **Step 3: Record results in this plan**

Document whether each step passed or any issues were found.

---

### Task 4: Add integration test for submit transcription request API endpoint

**Files:**
- Modify: `tests/test_request_submit.py` (extend existing test — add assertions for toast/refresh behavior at API level)

**Interfaces:**
- Consumes: `client: AsyncClient`, `db: AsyncSession`, `test_user: User`, `test_audio_file: AudioFile`, `TranscriptionRequestRepository`
- Produces: Enhanced test verifying the full flow: login → submit → verify 201 + status "pending" + DB record exists

- [ ] **Step 1: Review existing test**

The existing `test_submit_transcription_request_endpoint` (test_request_submit.py:14-42) already tests:
- POST /api/v1/requests/ returns 201
- Response has `id`, correct `audio_file_id`, correct `user_id`, status "pending"
- DB record exists with correct values

This test already covers the API endpoint. No new test needed — the API is unchanged.

- [ ] **Step 2: Verify existing test passes**

Run: `docker compose exec backend pytest tests/test_request_submit.py -v`
Expected: PASS

- [ ] **Step 3: Restart container**

Run: `docker compose restart backend`

---

### Task 5: Update docs/frontend-test-issues_v2.md to reflect Task 10 completion

**Files:**
- Modify: `docs/frontend-test-issues_v2.md`

**Interfaces:**
- Consumes: Current status of Task 10 in the consolidated table and section
- Produces: Updated documentation marking Task 10 as COMPLETE with implementation details

- [ ] **Step 1: Update the Task 10 section**

Change the section from:
```
### 🔴 CRITICAL: Task 10 — No transcription submission UI on dashboard
```
To:
```
### ✅ COMPLETE: Task 10 — Add transcription submission UI on dashboard
```

And add an implementation summary:
```
- **Fix applied:** Added a "Submit Transcription" button to each file row in `renderFileTable()` in `templates/dashboard.html`, with button order: Play → Submit Transcription → Download. Added a `submitTranscriptionRequest(fileId)` JavaScript function that POSTs to `/api/v1/requests/` with JSON body `{"audio_file_id": fileId}`, matching the existing XHR patterns in the dashboard. The button is disabled with a spinner during submission (matching the `retryRequest()` pattern), shows a success/error toast via `showToast()`, and refreshes the "My Requests" table on success.
- **Tests:** Extended `test_dashboard_includes_js_functions` and added `test_dashboard_has_submit_transcription_button` in `tests/test_frontend_routes.py`. Playwright MCP test documented as a manual end-to-end verification procedure.
```

- [ ] **Step 2: Update the consolidated table row**

Change:
```
| 10 | Task 10 | CRITICAL | No transcription submission UI on dashboard | NEW — OPEN |
```
To:
```
| 10 | Task 10 | CRITICAL | No transcription submission UI on dashboard | ✅ **COMPLETE** (fixed in `dashboard.html`) |
```

---

## Design Decisions (confirmed via Grill Me)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Button placement | Same Actions column | Minimal change; no colspan update needed; matches existing Download+Play coexistence |
| Button styling | `btn-outline-success` | Matches existing pattern — all 6 dashboard buttons use outline variants; no solid buttons |
| Button order | Play → Submit Transcription → Download | User preference; play first, then submit, then download |
| Button disabling | Disable + spinner ("Submitting...") | Matches `retryRequest()` pattern exactly; prevents double-submission |
| Button lookup | Row ID (`file-row-{id}`) + querySelector | Mirrors `retryRequest()` which uses `request-row-{id}`; requires adding `id` to file rows |
| Tests | Extend existing + new dedicated test + Playwright MCP | Matches codebase conventions; covers unit (function name) + integration (HTML text) + e2e (Playwright) levels |

## Self-Review

**1. Spec coverage:**
- ✅ Add "Submit Transcription" button to each file row in `renderFileTable()` — Task 2
- ✅ Add `submitTranscriptionRequest(fileId)` JS function that POSTs to `/api/v1/requests/` — Task 2
- ✅ On success, show a toast and refresh the requests table — Task 2
- ✅ Disable the button during submission to prevent duplicates — Task 2 (spinner + disabled)
- ✅ Tests — Tasks 1, 3, 4
- ✅ Documentation update — Task 5

**2. Placeholder scan:** No placeholders — all steps contain actual code or test assertions. Every "Steps to fix" item from the original issue doc is addressed with concrete code.

**3. Type consistency:**
- `submitTranscriptionRequest(fileId)` matches the function name requested in Task 10's steps
- `audio_file_id` is the correct JSON body key matching `TranscriptionRequestCreate` schema and the verified curl POST body
- `POST /api/v1/requests/` matches the actual endpoint in `requests.py:26`
- `showToast(message, type)` matches existing signature at `dashboard.html:169`
- `loadRequests(search, status, page, size)` matches existing signature at `dashboard.html:326`
- `requestState` matches existing global at `dashboard.html:324`
- Row ID pattern `file-row-{id}` mirrors `request-row-{id}` used in `retryRequest()`
- `spinner-border spinner-border-sm` matches Bootstrap 5 spinner classes

**4. colspan correction:** The original plan text mentioned changing colspan from 4 to 5, but this was corrected — the button goes in the existing Actions column, so the table remains 4 columns and colspan stays at 4. No colspan changes are needed.

**5. Button order correction:** Confirmed as Play → Submit Transcription → Download per user's explicit "play -> transcription -> download" preference (not Submit first as initially drafted).

---

**Plan complete and saved to `docs/superpowers/plans/2026-08-14-task10-transcription-submission-ui.md`.**

**Two execution options:**

1. **Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration. This is ideal here since we have 5 well-defined tasks with clear test boundaries.

2. **Inline Execution** — Execute all tasks in this session using executing-plans, batch execution with checkpoints for review.

**Which approach?**

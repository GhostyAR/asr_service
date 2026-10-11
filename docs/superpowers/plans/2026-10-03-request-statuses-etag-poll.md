# Lightweight Polling via `GET /requests/statuses` + ETag — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the dashboard from re-querying full transcription-request payloads every 3 seconds by adding a tiny status-only endpoint guarded by an ETag, so the poll costs one empty `304` when nothing has changed.

**Architecture:** A new `GET /api/v1/requests/statuses` endpoint returns `[{id, status}]` for exactly the rows the current filtered/paged view shows, plus an `ETag` derived from that payload. The client stores the ETag and sends `If-None-Match` on each tick; the server returns a bare `304` when the view is unchanged. The poll becomes a cheap gate — the expensive `GET /requests/` full load runs only when something actually changed.

**Tech Stack:** FastAPI 0.110 (async), SQLAlchemy 2.0 async + asyncpg, PostgreSQL 15, Pydantic 2.7, vanilla ES6 (`static/js/dashboard.js`), pytest + httpx.AsyncClient (Docker only).

## Global Constraints

- **Run tests inside Docker only:** `docker compose exec app pytest`. Never run pytest locally.
- **After every test-suite run, restart the container:** `docker compose restart app` — the suite drops all tables.
- **Work on a feature branch, never `dev` or `master`.** Create `feat/request-statuses-etag` before Task 1. Do not push to `dev`/`master`.
- **`@router.get("/statuses")` MUST be declared above `@router.get("/{request_id}")` in `app/api/v1/endpoints/requests.py`.** Verified empirically: Starlette matches in declaration order, so a route declared after the catch-all is swallowed and 404s. See Task 1.
- **All DB access is async** (`AsyncSession`, `asyncpg`). No sync sessions.
- **Response headers:** `ETag` on both `200` and `304`; `Cache-Control: no-store` on both.
- **No new dependencies.** No JS test runner, no `package.json`.
- **Logging:** `loguru` at INFO/WARNING/ERROR. No `print()`.
- **Errors surfaced with `HTTPException`.** No bare exceptions to routes.

## Known Gap (documented, not hidden)

The JavaScript change in Task 3 has **no automated test coverage** — the repo has zero JS test infrastructure (no `package.json`, no runner, no JS test files). Verification for Task 3 is manual: browser DevTools Network tab plus the Playwright MCP server. This is a deliberate decision, not an oversight. The endpoint contract in Tasks 1–2 **is** covered by pytest.

---

### Task 1: Repository method for status-only rows

**Files:**
- Modify: `app/db/repositories/transcription_request_repo.py` (append after `get_by_user`, ends line 77)
- Test: `tests/test_request_statuses_repo.py` (create)

**Interfaces:**
- Consumes: nothing from other tasks.
- Produces: `async def get_statuses_by_user(self, user_id: str, search: Optional[str] = None, status: Optional[str] = None, page: int = 1, size: int = 10) -> List[Tuple[str, str]]` — returns `(id, status)` string tuples in the same ordering as `get_by_user`, loading **only** the `id` and `status` columns (no `selectinload`, no blob relationship).

- [ ] **Step 1: Create the feature branch**

```bash
git checkout -b feat/request-statuses-etag
```

- [ ] **Step 2: Write the failing test**

Create `tests/test_request_statuses_repo.py`:

```python
"""
Unit tests for the status-only repository method used by the polling endpoint.
"""
import pytest

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


@pytest.mark.asyncio
async def test_get_statuses_returns_id_and_status_pairs(db, test_user, test_audio_file):
    """Returns (id, status) string tuples for the user's requests."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    rows = await repo.get_statuses_by_user(str(test_user.id))

    assert len(rows) == 1
    row_id, row_status = rows[0]
    assert str(request.id) == row_id
    assert row_status == "pending"


@pytest.mark.asyncio
async def test_get_statuses_reflects_status_transition(db, test_user, test_audio_file):
    """Status in the returned pair tracks the persisted column after an update."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    await repo.update_status(str(request.id), "processing", str(test_user.id))

    rows = await repo.get_statuses_by_user(str(test_user.id))
    assert rows[0][1] == "processing"


@pytest.mark.asyncio
async def test_get_statuses_excludes_other_users(db, test_user, test_user2, test_audio_file):
    """A second user's requests never appear in the first user's status list."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    rows = await repo.get_statuses_by_user(str(test_user2.id))

    assert rows == []


@pytest.mark.asyncio
async def test_get_statuses_respects_status_filter(db, test_user, test_audio_file):
    """The status filter narrows the result set to matching rows only."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_status(str(request.id), "completed", str(test_user.id))

    pending_rows = await repo.get_statuses_by_user(str(test_user.id), status="pending")
    completed_rows = await repo.get_statuses_by_user(str(test_user.id), status="completed")

    assert pending_rows == []
    assert len(completed_rows) == 1


@pytest.mark.asyncio
async def test_get_statuses_honours_pagination(db, test_user, test_audio_file):
    """Page 2 returns different rows than page 1 when more than one request exists."""
    repo = TranscriptionRequestRepository(db)
    first = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    second = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    page_one = await repo.get_statuses_by_user(str(test_user.id), page=1, size=1)
    page_two = await repo.get_statuses_by_user(str(test_user.id), page=2, size=1)

    assert len(page_one) == 1
    assert len(page_two) == 1
    assert page_one[0][0] != page_two[0][0]
    assert {page_one[0][0], page_two[0][0]} == {str(first.id), str(second.id)}
```

- [ ] **Step 3: Run the tests to verify they fail**

```bash
docker compose exec -T app pytest tests/test_request_statuses_repo.py -v
```

Expected: FAIL with `AttributeError: 'TranscriptionRequestRepository' object has no attribute 'get_statuses_by_user'`

- [ ] **Step 4: Restart the container after the test run**

```bash
docker compose restart app
```

- [ ] **Step 5: Implement the repository method**

In `app/db/repositories/transcription_request_repo.py`, append after `get_by_user` (which ends at line 77):

```python
    async def get_statuses_by_user(
        self,
        user_id: str,
        search: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        size: int = 10,
    ) -> List[Tuple[str, str]]:
        """
        Return (id, status) pairs for one page of the user's requests.

        Selects only the id and status columns — no relationship loading — so the
        polling endpoint stays cheap. Filtering, ordering and pagination mirror
        ``get_by_user`` exactly, so the pair set changes whenever the visible row
        set or any visible status changes.
        """
        try:
            user_id_uuid = uuid.UUID(str(user_id))
        except (ValueError, AttributeError, TypeError):
            return []
        query = select(TranscriptionRequest).where(TranscriptionRequest.user_id == user_id_uuid)
        if search:
            query = (
                query.join(TranscriptionRequest.audio_file)
                .where(
                    or_(
                        AudioFile.filename.ilike(f"%{search}%"),
                        TranscriptionRequest.result_text.ilike(f"%{search}%"),
                    )
                )
            )
        if status:
            query = query.where(TranscriptionRequest.status == status)
        result = await self.db.execute(
            query.order_by(TranscriptionRequest.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return [(str(row.id), row.status) for row in result.all()]
```

`Tuple` and `List` are already imported at line 2 (`from typing import Optional, List, Tuple`), so no import change is needed.

- [ ] **Step 6: Run the tests to verify they pass**

```bash
docker compose exec -T app pytest tests/test_request_statuses_repo.py -v
```

Expected: PASS — 5 passed

- [ ] **Step 7: Restart the container**

```bash
docker compose restart app
```

- [ ] **Step 8: Commit**

```bash
git add app/db/repositories/transcription_request_repo.py tests/test_request_statuses_repo.py
git commit -m "feat(repo): add status-only query for the polling endpoint

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: `GET /requests/statuses` endpoint with ETag + 304

**Files:**
- Modify: `app/schemas/transcription_request.py` (add `TranscriptionRequestStatusRead` after `TranscriptionRequestRead`, ends line 49)
- Modify: `app/api/v1/endpoints/requests.py:1` (add imports), `:26` (insert new route **above** the `{request_id}` route at line 55)
- Test: `tests/test_request_statuses_endpoint.py` (create)

**Interfaces:**
- Consumes: `TranscriptionRequestRepository.get_statuses_by_user(user_id, search, status, page, size) -> List[Tuple[str, str]]` from Task 1.
- Produces:
  - `app/schemas/transcription_request.py`: `class TranscriptionRequestStatusRead(BaseModel)` with `id: UUID4` and `status: str`, `model_config = ConfigDict(from_attributes=True)`.
  - `app/api/v1/endpoints/requests.py`: `GET /api/v1/requests/statuses` returning a JSON array of `TranscriptionRequestStatusRead`, with headers `ETag` and `Cache-Control: no-store`. Query params `search`, `status`, `page`, `size` match `GET /requests/`.
  - Helper `_compute_etag(pairs: List[Tuple[str, str]]) -> str` (module-private in the endpoints module).

- [ ] **Step 1: Write the failing test**

Create `tests/test_request_statuses_endpoint.py`:

```python
"""
Integration tests for the lightweight polling endpoint (ETag + 304).
"""
import pytest
from httpx import AsyncClient

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


async def _login(client: AsyncClient, user) -> dict:
    """Authenticate a fixture user and return the Authorization header."""
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": user.email, "password": "testpassword"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.asyncio
async def test_statuses_returns_id_and_status_only(
    client: AsyncClient, db, test_user, test_audio_file
):
    """The payload carries only id and status — no filenames, results or errors."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload == [{"id": str(request.id), "status": "pending"}]
    assert set(payload[0].keys()) == {"id", "status"}


@pytest.mark.asyncio
async def test_statuses_sets_etag_and_no_store(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Both the ETag and Cache-Control: no-store headers are present."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    assert response.headers.get("etag")
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_statuses_returns_304_when_unchanged(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Re-requesting with an If-None-Match from an unchanged view yields an empty 304."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    first = await client.get("/api/v1/requests/statuses", headers=headers)
    etag = first.headers["etag"]

    second = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": etag},
    )

    assert second.status_code == 304
    assert second.content == b""
    assert second.headers.get("etag") == etag
    assert second.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_statuses_etag_changes_when_status_transitions(
    client: AsyncClient, db, test_user, test_audio_file
):
    """After a status transition the stale ETag no longer matches, so a 200 returns."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    first = await client.get("/api/v1/requests/statuses", headers=headers)
    stale_etag = first.headers["etag"]

    await repo.update_status(str(request.id), "completed", str(test_user.id))

    after = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": stale_etag},
    )

    assert after.status_code == 200
    assert after.json() == [{"id": str(request.id), "status": "completed"}]
    assert after.headers["etag"] != stale_etag


@pytest.mark.asyncio
async def test_statuses_etag_changes_when_row_appears(
    client: AsyncClient, db, test_user, test_audio_file
):
    """A newly created request invalidates the previous ETag."""
    repo = TranscriptionRequestRepository(db)
    headers = await _login(client, test_user)

    empty = await client.get("/api/v1/requests/statuses", headers=headers)
    empty_etag = empty.headers["etag"]
    assert empty.json() == []

    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    after = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": empty_etag},
    )

    assert after.status_code == 200
    assert len(after.json()) == 1


@pytest.mark.asyncio
async def test_statuses_requires_authentication(client: AsyncClient):
    """An unauthenticated call is rejected before any query runs."""
    response = await client.get("/api/v1/requests/statuses")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_statuses_excludes_other_users(
    client: AsyncClient, db, test_user, test_user2, test_audio_file
):
    """A user only ever sees their own rows in the status payload."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user2)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_statuses_rejects_invalid_status_filter(
    client: AsyncClient, test_user
):
    """An unknown status value is a 400, matching GET /requests/ behaviour."""
    headers = await _login(client, test_user)

    response = await client.get(
        "/api/v1/requests/statuses", params={"status": "bogus"}, headers=headers
    )

    assert response.status_code == 400
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
docker compose exec -T app pytest tests/test_request_statuses_endpoint.py -v
```

Expected: FAIL — `GET /api/v1/requests/statuses` returns 404 (matched by the `{request_id}` catch-all), not 200/304/401.

- [ ] **Step 3: Restart the container**

```bash
docker compose restart app
```

- [ ] **Step 4: Add the response schema**

In `app/schemas/transcription_request.py`, append after `TranscriptionRequestRead` (file ends at line 49):

```python


class TranscriptionRequestStatusRead(BaseModel):
    """Minimal status projection for the dashboard polling endpoint.

    Deliberately excludes filename, result text and error message so each poll
    transfers only what is needed to detect a change in the visible row set.
    """

    id: UUID4 = Field(..., description="ID of the transcription request.")
    status: str = Field(
        ..., description="Current status: pending, processing, completed, or failed."
    )

    model_config = ConfigDict(from_attributes=True)
```

`UUID4`, `Field` and `ConfigDict` are already imported at line 4.

- [ ] **Step 5: Add the endpoint**

In `app/api/v1/endpoints/requests.py`, replace the import block at lines 1-12 with:

```python
import hashlib
from typing import List, Optional, Tuple

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.api.deps import get_async_db, get_current_user
from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.schemas.transcription_request import (
    TranscriptionRequestCreate,
    TranscriptionRequestRead,
    TranscriptionRequestStatusRead,
)
from app.services.request_service import submit_transcription_request
from app.schemas.user import UserRead
```

`from app.core.config import settings` (line 7) is **left in place** — it is pre-existing and already unused, and CLAUDE.md's "Surgical Changes" rule says to leave pre-existing dead code and merely mention it. Do not remove it.

Then insert this route **immediately before** `@router.get("/{request_id}")` (which is at line 55 of the current file):

```python
# NOTE: this route MUST stay above the "/{request_id}" route below.
# Starlette matches routes in declaration order, so declaring it after the
# catch-all would let "/statuses" be captured as request_id="statuses"
# and return 404. Verified empirically against the running app.
def _compute_etag(pairs: List[Tuple[str, str]]) -> str:
    """Hash the ordered (id, status) pairs into a strong ETag.

    Order-sensitive so that a row entering or leaving the visible set changes
    the tag even when the remaining statuses are identical.
    """
    digest = hashlib.sha256()
    for request_id, request_status in pairs:
        digest.update(f"{request_id}:{request_status}|".encode("utf-8"))
    return f'"{digest.hexdigest()}"'


@router.get("/statuses", response_model=List[TranscriptionRequestStatusRead])
async def list_transcription_request_statuses(
    request: Request,
    search: Optional[str] = Query(None, description="Search by stored filename"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Return id and status only for the rows the current filtered view shows.

    Designed for the dashboard's 3-second poll: the client sends the ETag from
    its previous response as ``If-None-Match`` and receives an empty ``304`` when
    nothing visible has changed, so the full ``GET /requests/`` payload is only
    fetched when a row's status or the visible row set actually changed.
    """
    valid_statuses = {"pending", "processing", "completed", "failed"}
    if status and status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}"
        )
    repo = TranscriptionRequestRepository(db)
    pairs = await repo.get_statuses_by_user(
        str(current_user.id),
        search=search,
        status=status,
        page=page,
        size=size,
    )
    etag = _compute_etag(pairs)
    response_headers = {"ETag": etag, "Cache-Control": "no-store"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=response_headers)
    payload = [
        {"id": request_id, "status": request_status}
        for request_id, request_status in pairs
    ]
    return JSONResponse(content=payload, headers=response_headers)
```

- [ ] **Step 6: Verify the module still imports cleanly**

```bash
docker compose exec -T app python -c "import app.api.v1.endpoints.requests as m; print('imported ok:', bool(m.router.routes))"
```

Expected: `imported ok: True`

- [ ] **Step 7: Verify the route ordering empirically**

```bash
docker compose exec -T app python -c "
from app.main import app
from starlette.routing import Match
scope = {'type':'http','method':'GET','path':'/api/v1/requests/statuses','headers':[],'query_string':b''}
for r in app.routes:
    m, _ = r.matches(scope)
    if m == Match.FULL:
        print('MATCH ->', getattr(r,'path',r)); break
"
```

Expected: `MATCH -> /api/v1/requests/statuses`

- [ ] **Step 8: Run the tests to verify they pass**

```bash
docker compose exec -T app pytest tests/test_request_statuses_endpoint.py -v
```

Expected: PASS — 8 passed

- [ ] **Step 9: Restart the container**

```bash
docker compose restart app
```

- [ ] **Step 10: Run the full suite for regressions**

```bash
docker compose exec -T app pytest -q
```

Expected: all tests pass. If any existing request/list test fails, investigate before proceeding.

- [ ] **Step 11: Restart the container**

```bash
docker compose restart app
```

- [ ] **Step 12: Commit**

```bash
git add app/schemas/transcription_request.py app/api/v1/endpoints/requests.py tests/test_request_statuses_endpoint.py
git commit -m "feat(api): add ETag-guarded GET /requests/statuses polling endpoint

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 3: Point the dashboard poll at the status endpoint

**Files:**
- Modify: `static/js/dashboard.js` — add `let lastStatusesEtag = null;` near the request state (line 352), add `pollStatuses()`, and change `pollRequests()` (lines 809-812)

**Interfaces:**
- Consumes: `GET /api/v1/requests/statuses` with query params `search`, `status`, `page`, `size` and optional `If-None-Match` header from Task 2. Responds `304` (empty) or `200` with a JSON array of `{id, status}`.
- Produces: no new exported symbols. Module-level state `lastStatusesEtag`.

**No automated test coverage for this task.** Verify manually per Steps 5–7 below.

- [ ] **Step 1: Add the ETag state variable**

In `static/js/dashboard.js`, find line 352:

```javascript
let requestState = { search: '', status: '', page: 1, size: 10 };
```

Replace it with:

```javascript
let requestState = { search: '', status: '', page: 1, size: 10 };

// ETag from the last /requests/statuses response. When the server answers 304
// this stays untouched, so the next tick reuses it. Reset whenever the visible
// view changes so the next poll re-establishes a baseline.
let lastStatusesEtag = null;
```

- [ ] **Step 2: Replace `pollRequests` with the status-gated poll**

In `static/js/dashboard.js`, replace the existing `pollRequests` function (lines 809-812):

```javascript
function pollRequests() {
  if (document.hidden) return;
  pollStatuses();
}
```

with:

```javascript
function pollRequests() {
  if (document.hidden) return;
  pollStatuses();
}

// Cheap change-detector: asks only for id+status of the rows currently in view.
// A 304 means nothing changed, so the expensive full load is skipped entirely.
function pollStatuses() {
  const params = new URLSearchParams();
  if (requestState.search) params.set('search', requestState.search);
  if (requestState.status) params.set('status', requestState.status);
  params.set('page', requestState.page);
  params.set('size', requestState.size);

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/requests/statuses?${params.toString()}`, true);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }
  if (lastStatusesEtag) {
    xhr.setRequestHeader('If-None-Match', lastStatusesEtag);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status === 304) {
      return; // nothing changed — no work to do
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const nextEtag = xhr.getResponseHeader('ETag');
      if (nextEtag) {
        // First poll of this view: adopt the ETag as the baseline without
        // reloading, because the full load already rendered these rows.
        if (lastStatusesEtag === null) {
          lastStatusesEtag = nextEtag;
          return;
        }
        if (nextEtag === lastStatusesEtag) {
          return;
        }
        lastStatusesEtag = nextEtag;
      }
      // The visible row set or a visible status changed — do the full load.
      loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
    }
  };

  xhr.onerror = () => {
    // Leave lastStatusesEtag untouched so the next tick re-sends it and can
    // still short-circuit with a 304.
  };

  xhr.send();
}
```

- [ ] **Step 3: Reset the ETag when the visible view changes**

In `static/js/dashboard.js`, normalise the arguments **before** comparing them — the raw parameters may be `undefined`, and `requestState` holds the previous values, so the comparison must happen against the normalised form.

The function currently begins:

```javascript
function loadRequests(search, status, page, size) {
  search = search || '';
  status = status || '';
  page = page || requestState.page;
  size = size || requestState.size;
  requestState.search = search;
```

Change it to:

```javascript
function loadRequests(search, status, page, size) {
  search = search || '';
  status = status || '';
  page = page || requestState.page;
  size = size || requestState.size;

  // A different filter/page is a different baseline; drop the cached ETag so
  // the next poll establishes a fresh one instead of comparing across views.
  if (
    search !== requestState.search ||
    status !== requestState.status ||
    page !== requestState.page ||
    size !== requestState.size
  ) {
    lastStatusesEtag = null;
  }

  requestState.search = search;
```

- [ ] **Step 4: Verify the file parses**

```bash
docker compose exec -T app python -c "
import pathlib, re
src = pathlib.Path('/app/static/js/dashboard.js').read_text(encoding='utf-8')
assert 'function pollStatuses' in src, 'pollStatuses missing'
assert 'If-None-Match' in src, 'If-None-Match missing'
assert 'lastStatusesEtag' in src, 'state var missing'
print('static checks OK; function count:', len(re.findall(r'^function ', src, re.M)))
"
```

Expected: `static checks OK; function count: NN`

- [x] **Step 5: Manual verification — no-change tick returns 304**

The poll only runs while a row is `pending`/`processing` (`updatePolling()`). The mock ASR now
sleeps for `MOCK_ASR_DELAY_SECONDS` (default 5), which is long enough to hold a row in flight —
so raise it rather than stopping the service: `MOCK_ASR_DELAY_SECONDS=60 docker compose up -d asr-service`.

1. `MOCK_ASR_DELAY_SECONDS=60 docker compose up -d asr-service` so transcription runs long
2. `docker compose up -d app` and open `http://localhost:8000/register`; create a user.
3. Upload an audio file and submit a transcription. It stays `processing` while the ASR sleeps.
4. Open DevTools → Network, filter by `statuses`.
5. Confirm repeated `statuses` requests every 3s with **Status 304** and a tiny **Size**.
6. Confirm no `GET /api/v1/requests/?…` accompanies them during this window.
7. Restore the delay for Step 6: `docker compose up -d asr-service`

> **Hard-reload the page after editing `static/js/dashboard.js`.** The browser will otherwise keep
> running the cached copy and the poll silently stays on the old code — verified during execution:
> the new endpoint was never called until a cache-bypassing reload.

A browser file upload is not required to verify this. Seeding a `pending` row directly in the
database is enough for the dashboard to render it and start polling on its own.

- [x] **Step 6: Manual verification — change triggers a full reload**

1. With the Network tab open and the row still in flight, restore the normal delay so the ASR
   responds: `docker compose up -d asr-service`
2. The row reaches a terminal state (`completed`; `failed` only if the retry budget in
   `asr_client.py` is exhausted first — max 2, 1s→2s backoff).
3. Confirm the next `statuses` request returns **200** with a body (ETag changed).
4. Confirm a `GET /api/v1/requests/?…` fires at that moment and the badge updates.

If the retry succeeds instead and the row goes straight to `completed`, that is equally valid —
assert the badge reaches any terminal state, not specifically `failed`.

- [x] **Step 7: Manual verification via Playwright MCP**

Use the Playwright MCP server as a cross-check:

1. `browser_navigate` to `http://localhost:8000/login`, log in.
2. Submit a transcription (a DB-seeded `pending` row works if file upload is unavailable).
3. `browser_network_requests` filtered on `statuses` — confirm 304s appear.
4. `browser_snapshot` — confirm the status badge reaches a terminal state without a manual page reload.

**Executed as described.** Observed: `statuses` → 200 once to set the baseline, then 12 consecutive
304s with no accompanying `/requests/?…` call; after flipping the row to `completed`, the next
`statuses` returned 200 and was immediately followed by a full `/requests/?…` reload, with the
badge and result text rendering without a manual refresh.

- [ ] **Step 8: Run the full Python suite for regressions**

```bash
docker compose exec -T app pytest -q
docker compose restart app
```

Expected: all pass.

- [ ] **Step 9: Commit**

```bash
git add static/js/dashboard.js
git commit -m "perf(dashboard): poll id+status with ETag instead of full request payload

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 4: Document the endpoint and the route-ordering hazard

**Files:**
- Modify: `docs/CONTEXT.md` — API endpoints table, Known issues section

**Interfaces:**
- Consumes: the shipped endpoint contract from Tasks 2–3.
- Produces: no code.

- [ ] **Step 1: Add the endpoint to the API table**

In `docs/CONTEXT.md`, find the API endpoints table and add this row after the `GET /requests/{request_id}/download` row:

```markdown
| `GET` | `/requests/statuses` | JWT | Polling support: returns `[{id, status}]` for the current `search`/`status`/`page`/`size` view. Sends `ETag` + `Cache-Control: no-store`; returns empty `304` when `If-None-Match` matches. **Must be declared above `/{request_id}`** — Starlette matches in declaration order. |
```

- [ ] **Step 2: Record the shadowing hazard**

In `docs/CONTEXT.md`, in the **Route note** paragraph that follows the API table (currently after the `POST /requests/` row note), append:

```markdown
> **Single-segment routes under `/api/v1/requests/` must be declared above `@router.get("/{request_id}")`.** Verified empirically: `GET /api/v1/requests/statuses` is fully captured by the catch-all when declared after it, and returns 404 rather than an error — `uuid.UUID("statuses")` raises `ValueError` into a `return None` in `get_by_id_and_user`. This affects any future single-segment route, not just `/statuses`.
```

- [ ] **Step 3: Verify Swagger renders the new endpoint**

```bash
docker compose exec -T app python -c "
import json, urllib.request
spec = json.load(urllib.request.urlopen('http://localhost:8000/openapi.json'))
path = spec['paths'].get('/api/v1/requests/statuses')
print('present:', path is not None)
print('params:', sorted(p['name'] for p in path['get']['parameters']))
print('responses:', sorted(path['get']['responses']))
"
```

Expected: `present: True`, params include `page`, `search`, `size`, `status`, and responses include `200`.

- [ ] **Step 4: Commit**

```bash
git add docs/CONTEXT.md
git commit -m "docs: record the statuses polling endpoint and route shadowing hazard

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Verification Summary

| Requirement | Verified by |
|---|---|
| Repository returns id+status only, filter-aware, paginated | Task 1 pytest (5 tests) |
| Endpoint returns minimal payload with ETag + no-store | Task 2 pytest (`test_statuses_sets_etag_and_no_store`) |
| Unchanged view → empty 304 | Task 2 pytest (`test_statuses_returns_304_when_unchanged`) |
| Status transition invalidates ETag | Task 2 pytest (`test_statuses_etag_changes_when_status_transitions`) |
| New row invalidates ETag | Task 2 pytest (`test_statuses_etag_changes_when_row_appears`) |
| Cross-user isolation | Task 2 pytest (`test_statuses_excludes_other_users`) |
| Auth required | Task 2 pytest (`test_statuses_requires_authentication`) |
| Route not shadowed by `/{request_id}` | Task 2 Step 7 empirical route match |
| Poll sends `If-None-Match`, skips full load on 304 | Task 3 Steps 5–7 (DevTools + Playwright) — **manual only** |
| Poll triggers full load on change | Task 3 Step 6 — **manual only** |
| Swagger correct | Task 4 Step 3 |

**Known gaps:** no automated JS test coverage (deliberate — no JS test infrastructure in repo); adaptive interval tuning explicitly deferred to a separate plan.

## Corrections Applied During Execution

Two defects in this plan were found by running it. Both are recorded here because the plan is the
artifact a future reader will consult.

1. **Task 1's `select(TranscriptionRequest)` was wrong on two counts.** It selected all nine
   columns — defeating the method's entire purpose — and `result.all()` rows did not support
   attribute access, so `row.id` raised `AttributeError`. Verified empirically against
   SQLAlchemy 2.0.30 / asyncpg: an entity select yields a `Row` without attribute access, while
   `select(TranscriptionRequest.id, TranscriptionRequest.status)` yields a `Row` that does and
   emits only the two columns. **The shipped code uses the column select.** If this snippet is
   ever copied, use the two-column form.

2. **Task 3's manual steps predate the mock ASR delay.** They said `docker compose stop
   asr-service`, which by then produced a failure path (retry exhaustion) rather than the intended
   slow-success path. Steps 5–7 now use `MOCK_ASR_DELAY_SECONDS` instead.

A third issue was environmental, not a plan defect: a stale `idle in transaction` Postgres backend
blocked `DROP TABLE` and made the first run take 5+ minutes. Clearing it restored the normal ~3s.
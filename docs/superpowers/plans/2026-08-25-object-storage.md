# MinIO Object Storage Migration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace local-disk audio storage (`UPLOAD_DIR/<sha256>.<ext>`) with S3-compatible object storage (MinIO in Docker Compose) behind the existing `app/services/storage.py` seam, using the `obstore` async client.

**Architecture:** `storage.py` remains the only storage-aware module; it wraps a lazy singleton `_ObjectStoreClient` over obstore. Uploads stream to a temp file (hash + size cap), then `put` to `s3://$S3_BUCKET/<sha256>.<ext>` with stat-based dedup. Transcription stages blobs to temp files via an async context manager with guaranteed cleanup; downloads stream object bodies through the app. Spec: `docs/superpowers/specs/2026-08-25-object-storage-design.md`.

**Tech Stack:** FastAPI (async), obstore (`obstore.store.S3Store` + `obstore.*_async` functions), aiofiles, Docker Compose (minio + minio/mc one-shot init), pytest inside Docker.

## Global Constraints

- **Never run pytest on the local machine.** All pytest commands run as `docker compose exec app pytest ...`. After any full test-suite run, **restart the container**: `docker compose restart app` (the suite drops all DB tables).
- Branch: work on `feat/object-storage` only. Commit after every task.
- Fully async end to end — no sync DB sessions, no blocking file I/O in request/background paths (aiofiles for chunk reads/writes; `mkstemp`/`unlink`/`listdir` metadata calls are acceptable sync microsecond-scale operations).
- No `print()` — use module loggers.
- 25 MB cap: `MAX_FILE_SIZE = 25 * 1024 * 1024`; allowed extensions `{".mp3", ".wav", ".m4a", ".ogg", ".flac"}` — both already enforced, must not change.
- ASR contract is frozen: `POST {ASR_SERVICE_URL}/transcribe`, multipart field `file`, response key `text`. `ASRClient` must not be modified.
- Object keys are flat: `<sha256-hex>.<ext>` = existing `audio_blobs.file_path` value. No schema changes, no Alembic migration.
- Mock/fake object storage in unit tests via the fake in `tests/fake_object_store.py`; only `tests/test_minio_integration.py` talks to real MinIO, and only when `RUN_MINIO_TESTS=1`.
- Surgical changes: don't refactor adjacent code; match existing style (module-level logger, docstring style).

---

### Task 1: Dependencies and configuration

**Files:**
- Modify: `requirements.txt`
- Modify: `app/core/config.py`
- Modify: `.env.example`
- Modify: `tests/conftest.py:12-27` (env defaults block)

**Interfaces:**
- Consumes: nothing new.
- Produces: `settings.S3_ENDPOINT: str`, `settings.S3_ACCESS_KEY: str`, `settings.S3_SECRET_KEY: str`, `settings.S3_BUCKET: str`, `settings.STAGING_DIR: str` (all readable after import; `UPLOAD_DIR` no longer exists). Later tasks construct the store client from these exact names.

- [ ] **Step 1: Add dependencies to `requirements.txt`**

Append at the end:

```
obstore>=0.5,<2
aiofiles>=23.2,<26
```

(Range pins instead of exact pins because obstore's release cadence is independent of the Rust `object_store` crate; the `<2` guard excludes future breaking rewrites.)

- [ ] **Step 2: Add S3 settings and remove UPLOAD_DIR from `app/core/config.py`**

Replace the `# Application` block (currently lines 22-24):

```python
    # Application
    DEBUG: bool = Field(False, env="DEBUG")

    # Object storage (MinIO, S3-compatible)
    S3_ENDPOINT: str = Field("http://localhost:9000", env="S3_ENDPOINT")
    S3_ACCESS_KEY: str = Field("minioadmin", env="S3_ACCESS_KEY")
    S3_SECRET_KEY: str = Field("minioadmin", env="S3_SECRET_KEY")
    S3_BUCKET: str = Field("asr-audio", env="S3_BUCKET")
    STAGING_DIR: str = Field("./staging", env="STAGING_DIR")
```

The line `UPLOAD_DIR: str = Field("./uploads", env="UPLOAD_DIR")` is deleted. Defaults match the compose values so local container runs work without extra `.env` entries.

- [ ] **Step 3: Update `.env.example`**

Replace the `# Application` section (currently lines 17-19) with:

```
# Application
DEBUG=True

# Object storage (MinIO)
S3_ENDPOINT=http://minio:9000
S3_ACCESS_KEY=minioadmin
S3_SECRET_KEY=minioadmin
S3_BUCKET=asr-audio
STAGING_DIR=./staging
```

- [ ] **Step 4: Add test env defaults in `tests/conftest.py`**

Inside the `else:` block (after `os.environ.setdefault("DEBUG", "True")`, line 27), add:

```python
    os.environ.setdefault("S3_ENDPOINT", "http://localhost:9000")
    os.environ.setdefault("S3_ACCESS_KEY", "test-access-key")
    os.environ.setdefault("S3_SECRET_KEY", "test-secret-key")
    os.environ.setdefault("S3_BUCKET", "test-bucket")
    os.environ.setdefault("STAGING_DIR", "./staging_test")
```

(Required pydantic fields would otherwise crash Settings at import in tests.)

- [ ] **Step 5: Rebuild and verify inside Docker**

```bash
docker compose build app
docker compose up -d
docker compose exec app python -c "import obstore, aiofiles; from app.core.config import settings; print(settings.S3_ENDPOINT, settings.S3_BUCKET)"
```

Expected: prints `http://localhost:9000 asr-audio` with no import errors.

Also confirm no code references `UPLOAD_DIR` outside `storage.py` / `uploads.py` / `request_service.py` / `audio_blob_repo.py` (those four are fixed in Tasks 2–4):

```bash
grep -rn "UPLOAD_DIR" app/ tests/
```

Expected: matches only in the four files above plus config diff history.

- [ ] **Step 6: Commit**

```bash
git add requirements.txt app/core/config.py .env.example tests/conftest.py
git commit -m "feat(storage): add obstore/aiofiles deps and S3_* settings, drop UPLOAD_DIR"
```

---

### Task 2: Fake store helper + upload path in storage.py

**Files:**
- Create: `tests/fake_object_store.py`
- Modify: `app/services/storage.py` (add client wrapper, `_temp_file`, rewrite `save_upload_file` as async; keep `validate_upload`, `FileSizeExceeded`, and — until Task 4 — `get_file_path` untouched)
- Create: `tests/test_storage_object.py`

**Interfaces:**
- Consumes: `settings.S3_*`, `settings.STAGING_DIR` (Task 1).
- Produces (later tasks rely on these exact names/signatures):
  - `async save_upload_file(upload_file, user_id: str, max_size: Optional[int] = None) -> dict` returning `{"stored_filename": <key>, "file_path": <key>, "size": int, "checksum": str}` where key is `<checksum><ext>`.
  - `_ObjectStoreClient` with methods `async exists(key) -> bool`, `async put_from_path(key, path, content_type=None)`, `async get_stream(key)` (coroutine → async iterator of `bytes`), `async delete(key)`.
  - `storage._client` module attribute (the singleton slot tests monkeypatch).
  - `FakeObjectStore` mirroring `_ObjectStoreClient`'s public methods exactly.

- [ ] **Step 1: Create `tests/fake_object_store.py`**

```python
"""In-memory stand-in mirroring app.services.storage._ObjectStoreClient."""
from pathlib import Path


class FakeGetResult:
    def __init__(self, data: bytes):
        self._data = data

    def stream(self):
        async def _gen():
            mid = len(self._data) // 2
            for part in (self._data[:mid], self._data[mid:]):
                if part:
                    yield part
        return _gen()


class FakeObjectStore:
    """Dict-backed object store. Keys map to bytes."""

    def __init__(self):
        self.objects = {}
        self.put_calls = []  # list of (key, content_type)

    async def exists(self, key: str) -> bool:
        return key in self.objects

    async def put_from_path(self, key: str, path, content_type=None):
        self.objects[key] = Path(path).read_bytes()
        self.put_calls.append((key, content_type))

    async def get_stream(self, key: str):
        if key not in self.objects:
            raise FileNotFoundError(key)
        return FakeGetResult(self.objects[key]).stream()

    async def delete(self, key: str):
        self.objects.pop(key, None)
```

- [ ] **Step 2: Write the failing tests in `tests/test_storage_object.py`**

```python
"""Unit tests for the object-storage implementation of app.services.storage.

Uses FakeObjectStore (no real MinIO). validate_upload tests stay in
tests/test_storage.py and are unaffected.
"""
import hashlib
import io
import os

import pytest

from app.core.config import settings
from app.services import storage
from tests.fake_object_store import FakeObjectStore


class FakeUploadFile:
    """Duck-typed stand-in for fastapi.UploadFile."""
    def __init__(self, filename: str, data: bytes, content_type="audio/mpeg"):
        self.filename = filename
        self.content_type = content_type
        self.file = io.BytesIO(data)


@pytest.fixture(autouse=True)
def isolated_staging_dir(tmp_path, monkeypatch):
    """Point STAGING_DIR at a fresh temp dir so tests never share state."""
    monkeypatch.setattr(settings, "STAGING_DIR", str(tmp_path))
    yield str(tmp_path)


@pytest.fixture
def store(monkeypatch):
    fake = FakeObjectStore()
    monkeypatch.setattr(storage, "_client", fake)
    yield fake


@pytest.mark.asyncio
async def test_save_upload_file_uploads_object(store):
    data = b"hello audio"
    result = await storage.save_upload_file(FakeUploadFile("song.mp3", data), "user-1")
    checksum = hashlib.sha256(data).hexdigest()
    assert result["checksum"] == checksum
    assert result["size"] == len(data)
    assert result["file_path"] == f"{checksum}.mp3"
    assert result["stored_filename"] == f"{checksum}.mp3"
    assert store.objects[f"{checksum}.mp3"] == data


@pytest.mark.asyncio
async def test_save_upload_file_dedup_skips_put(store):
    data = b"duplicate content"
    first = await storage.save_upload_file(FakeUploadFile("a.mp3", data), "user-1")
    second = await storage.save_upload_file(FakeUploadFile("b.mp3", data), "user-2")
    assert first["file_path"] == second["file_path"]
    assert len(store.put_calls) == 1  # second upload skipped the put


@pytest.mark.asyncio
async def test_save_upload_file_oversize_raises_and_cleans_temp(store, isolated_staging_dir):
    with pytest.raises(storage.FileSizeExceeded):
        await storage.save_upload_file(
            FakeUploadFile("big.mp3", b"x" * 1024), "user-1", max_size=100
        )
    assert os.listdir(isolated_staging_dir) == []  # temp file removed by context manager
    assert store.objects == {}
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_storage_object.py -v
```

Expected: FAIL — `save_upload_file` currently returns a dict synchronously but the test awaits a coroutine-shaped call and the dedup/temp behaviors don't exist yet (`TypeError`/`AttributeError` failures are fine; what matters is red, not the specific error).

Note: if the container was built before Task 1, rebuild first. If `app` isn't running, use `docker compose run --rm app pytest ...`.

- [ ] **Step 4: Implement the upload path in `app/services/storage.py`**

Add imports (extend, don't replace — `os`, `logging`, `hashlib`, `tempfile`, `Optional` already imported):

```python
from contextlib import asynccontextmanager, suppress
from typing import AsyncIterator

import aiofiles
import obstore
from obstore.store import S3Store
```

Add below `logger = logging.getLogger(__name__)`:

```python
_client: Optional["_ObjectStoreClient"] = None


class _ObjectStoreClient:
    """Thin async wrapper over obstore. The only object-storage-aware code."""

    def __init__(self, store: "S3Store"):
        self._store = store

    async def exists(self, key: str) -> bool:
        try:
            await obstore.head_async(self._store, key)
            return True
        except FileNotFoundError:
            # obstore maps missing objects to Python's FileNotFoundError
            return False

    async def put_from_path(self, key: str, path: str, content_type=None):
        kwargs = {"attributes": {"contentType": content_type}} if content_type else {}
        await obstore.put_async(self._store, key, str(path), **kwargs)

    async def get_stream(self, key: str):
        """Return an async iterator of byte chunks for the object body."""
        result = await obstore.get_async(self._store, key)

        async def _gen():
            async for chunk in result.stream():
                yield chunk.to_pybytes()

        return _gen()

    async def delete(self, key: str):
        try:
            await obstore.delete_async(self._store, key)
        except FileNotFoundError:
            pass


def _get_client() -> "_ObjectStoreClient":
    global _client
    if _client is None:
        store = S3Store(
            bucket=settings.S3_BUCKET,
            endpoint=settings.S3_ENDPOINT,
            access_key_id=settings.S3_ACCESS_KEY,
            secret_access_key=settings.S3_SECRET_KEY,
        )
        _client = _ObjectStoreClient(store)
    return _client
```

Add the shared temp-file context manager and the rewritten upload function (replacing the entire current `save_upload_file`):

```python
@asynccontextmanager
async def _temp_file(suffix: str) -> AsyncIterator[str]:
    """
    Yield a temp file path inside STAGING_DIR, guaranteeing unlink on exit.

    Covers success, exceptions, and task cancellation (finally always runs).
    """
    fd, path = tempfile.mkstemp(suffix=suffix, dir=settings.STAGING_DIR)
    os.close(fd)
    try:
        yield path
    finally:
        with suppress(OSError):
            os.unlink(path)


async def save_upload_file(upload_file, user_id: str, max_size: Optional[int] = None) -> dict:
    """
    Stream an uploaded audio file into object storage (content-addressable).

    The upload streams to a temp file while computing the SHA256 checksum and
    enforcing ``max_size``; the object is then put at
    ``<sha256_checksum>.<ext>`` unless an identical object already exists
    (byte-level dedup across all users). The temp file is removed on every
    outcome by ``_temp_file``.

    Args:
        upload_file: A file-like object with ``.filename``, ``.file`` and
            optionally ``.content_type`` attributes (e.g. FastAPI UploadFile).
        user_id: ID of the uploading user (kept for interface compatibility;
            the object key is content-addressable, not per-user).
        max_size: Optional maximum file size in bytes.

    Returns:
        Dictionary with stored_filename, file_path (both = object key),
        size, and checksum.

    Raises:
        FileSizeExceeded: If the file exceeds ``max_size``.
    """
    original_filename = upload_file.filename
    _, ext = os.path.splitext(original_filename)
    ext = ext.lower()

    sha256_hash = hashlib.sha256()
    size = 0
    client = _get_client()

    async with _temp_file(ext) as temp_path:
        async with aiofiles.open(temp_path, "wb") as f:
            while chunk := upload_file.file.read(1024 * 1024):  # 1 MB chunks
                size += len(chunk)
                if max_size is not None and size > max_size:
                    raise FileSizeExceeded(max_size)
                await f.write(chunk)
                sha256_hash.update(chunk)

        checksum = sha256_hash.hexdigest()
        key = f"{checksum}{ext}"
        if not await client.exists(key):
            content_type = getattr(upload_file, "content_type", None)
            await client.put_from_path(key, temp_path, content_type=content_type or None)

    return {
        "stored_filename": key,
        "file_path": key,
        "size": size,
        "checksum": checksum,
    }
```

Ensure `os.makedirs(settings.STAGING_DIR, exist_ok=True)` runs once so `mkstemp(dir=...)` never fails on a missing directory — add it at the top of `_temp_file`:

```python
    os.makedirs(settings.STAGING_DIR, exist_ok=True)
```

Do NOT touch `get_file_path`, `validate_upload`, or `FileSizeExceeded` in this task (`get_file_path` still has callers until Task 4).

- [ ] **Step 5: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_storage_object.py tests/test_storage.py -v
```

Expected: all PASS (new tests green; old `validate_upload` suite untouched and green).

- [ ] **Step 6: Commit**

```bash
git add tests/fake_object_store.py tests/test_storage_object.py app/services/storage.py
git commit -m "feat(storage): object-storage upload path with dedup and guaranteed temp cleanup"
```

---

### Task 3: Staging, streaming download, delete, and startup sweep

**Files:**
- Modify: `app/services/storage.py`
- Modify: `tests/test_storage_object.py`

**Interfaces:**
- Consumes: `_ObjectStoreClient.get_stream/delete` (Task 2), `settings.STAGING_DIR`.
- Produces:
  - `class BlobIntegrityError(Exception)` — raised when a staged blob's hash mismatches its key/checksum.
  - `@asynccontextmanager staged_blob_file(blob)` yielding a temp file `str` path; `blob` needs `.file_path` (key), `.stored_filename` (for extension), `.sha256_checksum`.
  - `async stream_blob(key: str)` → coroutine returning an async iterator of `bytes` chunks (raises `FileNotFoundError` for missing keys).
  - `async delete_object(key: str) -> None` — best-effort; logs WARNING on unexpected failure, never raises.
  - `sweep_staging_dir() -> int` — sync; deletes stale temp files left by hard kills; returns count removed.

- [ ] **Step 1: Write failing tests (append to `tests/test_storage_object.py`)**

```python
from types import SimpleNamespace

from app.services import storage as storage_module


@pytest.mark.asyncio
async def test_staged_blob_file_yields_matching_content(store, isolated_staging_dir):
    data = b"staged audio payload"
    key = hashlib.sha256(data).hexdigest() + ".mp3"
    store.objects[key] = data
    blob = SimpleNamespace(file_path=key, stored_filename=key,
                           sha256_checksum=hashlib.sha256(data).hexdigest())
    async with storage.staged_blob_file(blob) as path:
        with open(path, "rb") as f:
            assert f.read() == data
        assert os.path.dirname(path) == isolated_staging_dir
        assert path.endswith(".mp3")
    assert os.path.exists(path) is False  # cleaned up on exit


@pytest.mark.asyncio
async def test_staged_blob_file_checksum_mismatch_raises(store):
    store.objects["deadbeef.mp3"] = b"tampered"
    blob = SimpleNamespace(file_path="deadbeef.mp3", stored_filename="deadbeef.mp3",
                           sha256_checksum="0" * 64)
    with pytest.raises(storage.BlobIntegrityError):
        async with storage.staged_blob_file(blob) as path:
            pass


@pytest.mark.asyncio
async def test_staged_blob_file_cleans_up_on_asr_failure(store):
    data = b"payload"
    key = hashlib.sha256(data).hexdigest() + ".wav"
    store.objects[key] = data
    blob = SimpleNamespace(file_path=key, stored_filename=key,
                           sha256_checksum=hashlib.sha256(data).hexdigest())
    with pytest.raises(RuntimeError):
        async with storage.staged_blob_file(blob) as path:
            raise RuntimeError("simulated ASR failure")
    assert os.path.exists(path) is False


@pytest.mark.asyncio
async def test_stream_blob_returns_chunks(store):
    data = b"chunky"
    key = "abc.mp3"
    store.objects[key] = data
    chunks = []
    async for chunk in await storage.stream_blob(key):
        chunks.append(chunk)
    assert b"".join(chunks) == data


@pytest.mark.asyncio
async def test_delete_object_removes_and_is_best_effort(store):
    store.objects["gone.mp3"] = b"x"
    await storage.delete_object("gone.mp3")
    assert "gone.mp3" not in store.objects
    await storage.delete_object("never-existed.mp3")  # must not raise


def test_sweep_staging_dir_removes_stale_files(isolated_staging_dir):
    stale = os.path.join(isolated_staging_dir, "leftover.tmp")
    keep_dir = os.path.join(isolated_staging_dir, "subdir")
    os.makedirs(keep_dir)
    with open(stale, "w") as f:
        f.write("junk")
    removed = storage.sweep_staging_dir()
    assert removed == 1
    assert not os.path.exists(stale)
    assert os.path.isdir(keep_dir)  # directories untouched
```

Remove the now-unneeded `from app.services import storage as storage_module` alias line if your linter flags it — reference `storage` directly as the other tests do.

- [ ] **Step 2: Run tests to verify they fail**

```bash
docker compose exec app pytest tests/test_storage_object.py -v
```

Expected: the six new tests FAIL with `AttributeError` (`BlobIntegrityError`, `staged_blob_file`, `stream_blob`, `delete_object`, `sweep_staging_dir` don't exist); Task 2 tests still PASS.

- [ ] **Step 3: Implement in `app/services/storage.py`**

Add exception class next to `FileSizeExceeded`:

```python
class BlobIntegrityError(Exception):
    """Raised when a downloaded blob's SHA256 does not match its expected checksum."""
```

Add after `save_upload_file`:

```python
@asynccontextmanager
async def staged_blob_file(blob) -> AsyncIterator[str]:
    """
    Stage a stored blob to a local temp file for processing (e.g. ASR).

    Streams the object from bucket storage, verifying the SHA256 checksum
    against ``blob.sha256_checksum``. The temp file is deleted on every
    exit path, including transcription failure, timeout, and cancellation.

    Args:
        blob: Object with ``file_path`` (object key), ``stored_filename``
            (extension source) and ``sha256_checksum`` attributes — i.e. an
            ``AudioBlob``.

    Yields:
        Absolute path to the staged temp file.

    Raises:
        BlobIntegrityError: If the staged bytes' checksum does not match.
        FileNotFoundError: If the object does not exist.
    """
    _, ext = os.path.splitext(blob.stored_filename or blob.file_path)
    ext = ext.lower() or ".bin"

    async with _temp_file(ext) as temp_path:
        hasher = hashlib.sha256()
        async with aiofiles.open(temp_path, "wb") as f:
            async for chunk in await _get_client().get_stream(blob.file_path):
                await f.write(chunk)
                hasher.update(chunk)
        if hasher.hexdigest() != blob.sha256_checksum:
            raise BlobIntegrityError(
                f"Checksum mismatch for {blob.file_path}: "
                f"expected {blob.sha256_checksum}, got {hasher.hexdigest()}"
            )
        yield temp_path


async def stream_blob(key: str):
    """Return an async iterator over the object's byte chunks (for downloads)."""
    return await _get_client().get_stream(key)


async def delete_object(key: str) -> None:
    """Best-effort object deletion; never raises.

    A leaked object beats a corrupted delete flow, matching the repo layer's
    semantics: failures are logged, not propagated.
    """
    try:
        await _get_client().delete(key)
    except Exception as e:
        logger.warning("Could not delete object %s: %s", key, e)


def sweep_staging_dir() -> int:
    """
    Delete leftover files in STAGING_DIR (e.g. from a hard process kill).

    Called once at application startup when nothing is in flight, so every
    regular file in the directory is safe to remove. Directories are kept.

    Returns:
        Number of files removed.
    """
    if not os.path.isdir(settings.STAGING_DIR):
        return 0
    removed = 0
    for name in os.listdir(settings.STAGING_DIR):
        path = os.path.join(settings.STAGING_DIR, name)
        try:
            if os.path.isfile(path):
                os.unlink(path)
                removed += 1
        except OSError as e:
            logger.warning("Could not remove stale staging file %s: %s", path, e)
    if removed:
        logger.info("Swept %d stale file(s) from staging dir %s", removed, settings.STAGING_DIR)
    return removed
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
docker compose exec app pytest tests/test_storage_object.py tests/test_storage.py -v
```

Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add app/services/storage.py tests/test_storage_object.py
git commit -m "feat(storage): blob staging with checksum verify, stream/download, best-effort delete, startup sweep"
```

---

### Task 4: Rewire consumers (uploads endpoint, request service, blob repo) and fix affected tests

**Files:**
- Modify: `app/api/v1/endpoints/uploads.py`
- Modify: `app/services/request_service.py:88-108`
- Modify: `app/db/repositories/audio_blob_repo.py:87-101`
- Modify: `app/services/storage.py` (delete now-unused `get_file_path`)
- Modify: `tests/conftest.py` (add shared `fake_object_store` fixture)
- Modify: `tests/test_uploads.py`, `tests/test_upload_cross_user.py`, `tests/test_list_endpoint.py`, `tests/test_audio_endpoint.py`, `tests/test_blob_repo.py`, `tests/test_audio_file_repo.py` (fixture injection only)

**Interfaces:**
- Consumes: `storage.save_upload_file`, `storage.stream_blob`, `storage.staged_blob_file`, `storage.delete_object` (Tasks 2–3 signatures verbatim).
- Produces: unchanged HTTP API (same routes, status codes, JSON shapes, headers). Nothing downstream depends on this task except the running app itself.

- [ ] **Step 1: Add the shared fixture to `tests/conftest.py`** (after the `db` fixture, ~line 70):

```python
@pytest.fixture
def fake_object_store(monkeypatch):
    """Route storage calls through FakeObjectStore (no real MinIO)."""
    from app.services import storage
    from tests.fake_object_store import FakeObjectStore
    fake = FakeObjectStore()
    monkeypatch.setattr(storage, "_client", fake)
    yield fake
```

- [ ] **Step 2: Rewire `app/api/v1/endpoints/uploads.py`**

Imports: remove `from fastapi.responses import FileResponse`, `import os`, and `get_file_path` from the storage import; add `from fastapi.responses import StreamingResponse` and extend the storage import to `from app.services import storage` plus `from app.services.storage import save_upload_file, validate_upload, FileSizeExceeded`.

In `upload_file`, make the save call async (only this line changes):

```python
        upload_result = await save_upload_file(
            file, str(current_user.id), max_size=MAX_FILE_SIZE
        )
```

(the old positional `settings.UPLOAD_DIR` argument is dropped; `MAX_FILE_SIZE` stays defined locally as-is)

Replace the body of `download_file` after the ownership check:

```python
    try:
        stream = await storage.stream_blob(file.blob.file_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found on disk",
        )
    return StreamingResponse(
        stream,
        media_type=file.blob.mime_type,
        headers={"Content-Disposition": f'attachment; filename="{file.filename}"'},
    )
```

(`settings` import may become unused here — check with grep and remove only if this file no longer uses it.)

- [ ] **Step 3: Rewire `app/services/request_service.py`**

In `_process_transcription_request`, replace the path-resolution + transcription block (lines 96-108):

```python
        # Stage the blob from object storage to a temp file (checksum-verified,
        # guaranteed cleanup even on failure/cancellation), then transcribe it.
        async with storage.staged_blob_file(audio_file.blob) as file_path:
            asr_client = ASRClient()
            try:
                # Transcribe the audio file
                result = await asr_client.transcribe(file_path)
                # Update request with result
                await request_repo.update_result(request_id, result, user_id)
                logger.info(f"Completed transcription request {request_id}")
            finally:
                await asr_client.close()
```

Nothing else in the function changes. `BlobIntegrityError` and `FileNotFoundError` propagate to the surrounding `except Exception` handler, which marks the request failed via `update_error` — that behavior is already correct.

- [ ] **Step 4: Rewire `app/db/repositories/audio_blob_repo.py`**

Replace the physical-file deletion block (lines 87-100):

```python
        # Only delete the object when no references remain
        if ref_count == 0:
            try:
                await storage.delete_object(blob.file_path)
            except Exception as e:
                logger.warning("Could not delete object %s: %s", blob.file_path, e)
        else:
            logger.info(
                "Blob %s still has %d references — keeping object", checksum, ref_count
            )
```

`storage.delete_object` is itself best-effort, but keep the defensive try/except to preserve the method's never-fail contract. Remove the now-unused `import os` at the top of the file.

- [ ] **Step 5: Remove `get_file_path` from `app/services/storage.py`** — the whole function (lines ~99-105 pre-task). Verify nothing references it:

```bash
grep -rn "get_file_path\|UPLOAD_DIR" app/ tests/
```

Expected: no matches.

- [ ] **Step 6: Inject the fake store into tests that reach storage**

Add the `fake_object_store` fixture parameter to these test functions (signature-only edits; assertions unchanged):

| File | Test | Why |
|---|---|---|
| `tests/test_uploads.py` | `test_upload_valid_file` | performs real uploads (201 path) |
| `tests/test_uploads.py` | `test_upload_oversized_file` | reaches `save_upload_file` before raising |
| `tests/test_upload_cross_user.py` | `test_cross_user_blob_dedup` | two successful uploads |
| `tests/test_list_endpoint.py` | whichever test(s) POST to `/api/v1/uploads/upload` expecting 201 (lines ~112, ~125) | successful uploads |
| `tests/test_audio_endpoint.py` | download tests hitting `/api/v1/uploads/files/{id}/download` (lines ~26, ~39) — also seed the fake: `fake_object_store.objects[test_audio_file.blob.file_path] = b"fake audio"` (add `test_audio_file` and `fake_object_store` params) | download streams the object |
| `tests/test_blob_repo.py` | `test_delete_removes_blob` (line ~108) | `repo.delete` now calls `storage.delete_object` |
| `tests/test_audio_file_repo.py` | `test_delete` (line ~224) if it cascades into `AudioBlobRepository.delete` — check whether the run in Step 7 fails without the fixture and add it only then |

Example transformation (they all look like this):

```python
# before
async def test_upload_valid_file(client):
# after
async def test_upload_valid_file(client, fake_object_store):
```

- [ ] **Step 7: Run the full suite**

```bash
docker compose exec app pytest -v
```

Expected: all PASS. If any test fails trying to reach `http://localhost:9000`, it reached storage without the fake — add `fake_object_store` to that test (this is how the conditional entry in the table above resolves).

- [ ] **Step 8: Restart the container (mandatory after full-suite runs)**

```bash
docker compose restart app
```

- [ ] **Step 9: Commit**

```bash
git add app/api/v1/endpoints/uploads.py app/services/request_service.py app/db/repositories/audio_blob_repo.py app/services/storage.py tests/
git commit -m "feat(storage): route upload/download/transcribe/delete through object storage"
```

---

### Task 5: Compose services (MinIO + init) and startup sweep wiring

**Files:**
- Modify: `docker-compose.yml`
- Modify: `app/main.py:34-40` (`on_startup`)

**Interfaces:**
- Consumes: `storage.sweep_staging_dir()` (Task 3), `settings.STAGING_DIR` default `./staging`.
- Produces: reachable MinIO at `http://minio:9000` inside the compose network with `$S3_BUCKET` created before `app` boots; `RUN_MINIO_TESTS=1` usable in Task 6.

- [ ] **Step 1: Add MinIO services to `docker-compose.yml`**

Insert between `asr-service` and `app` service definitions:

```yaml
  minio:
    image: minio/minio:latest
    container_name: asr_minio
    restart: unless-stopped
    command: server /data --console-address ":9001"
    environment:
      - MINIO_ROOT_USER=${S3_ACCESS_KEY:-minioadmin}
      - MINIO_ROOT_PASSWORD=${S3_SECRET_KEY:-minioadmin}
    volumes:
      - minio_data:/data
    ports:
      - "19000:9000"
      - "19001:9001"
    healthcheck:
      test: ["CMD-SHELL", "curl -f http://localhost:9000/minio/health/live || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 5

  minio-init:
    image: minio/mc:latest
    container_name: asr_minio_init
    restart: "no"
    depends_on:
      minio:
        condition: service_healthy
    environment:
      - S3_ACCESS_KEY=${S3_ACCESS_KEY:-minioadmin}
      - S3_SECRET_KEY=${S3_SECRET_KEY:-minioadmin}
      - S3_BUCKET=${S3_BUCKET:-asr-audio}
    entrypoint: >
      /bin/sh -c "
      mc alias set local http://minio:9000 $${S3_ACCESS_KEY} $${S3_SECRET_KEY} &&
      mc mb --ignore-existing local/$${S3_BUCKET}
      "
```

If the MinIO image lacks `curl` (healthcheck stays `unhealthy` — check `docker compose ps`), swap the healthcheck test line for the documented fallback:

```yaml
      test: ["CMD-SHELL", "timeout 5 sh -c 'exec 3<>/dev/tcp/localhost/9000' || exit 1"]
```

Update the `app` service — environment additions:

```yaml
      - S3_ENDPOINT=http://minio:9000
      - S3_ACCESS_KEY=${S3_ACCESS_KEY:-minioadmin}
      - S3_SECRET_KEY=${S3_SECRET_KEY:-minioadmin}
      - S3_BUCKET=${S3_BUCKET:-asr-audio}
      - STAGING_DIR=/app/staging
```

and dependency replacement (replaces the current `depends_on: db: condition: service_healthy`):

```yaml
    depends_on:
      db:
        condition: service_healthy
      minio:
        condition: service_healthy
      minio-init:
        condition: service_completed_successfully
```

Add to the top-level `volumes:` section:

```yaml
  minio_data:
```

- [ ] **Step 2: Wire the startup sweep into `app/main.py`**

Extend `on_startup` (add the import at the top: `from app.services import storage`):

```python
@app.on_event("startup")
async def on_startup():
    """Configure logging, create tables, sweep stale staging files."""
    configure_logging(debug=settings.DEBUG)
    # Create tables if they don't exist (for dev; in prod use Alembic)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Remove temp files orphaned by hard kills (SIGKILL/OOM) — safe at startup
    # because nothing is in flight yet.
    storage.sweep_staging_dir()
```

- [ ] **Step 3: Bring up the stack and verify ordering + bucket**

```bash
docker compose build app
docker compose up -d
docker compose ps
docker compose logs minio-init
```

Expected: `asr_minio_init` exits 0 with `Bucket created successfully` (or `already exists`); `asr_db`, `asr_minio`, `asr_app` healthy/up; `asr_app` started only after init completed. Confirm from inside the app container that the bucket is visible:

```bash
docker compose exec app python -c "import obstore; from obstore.store import S3Store; s = S3Store(bucket='asr-audio', endpoint='http://minio:9000', access_key_id='minioadmin', secret_access_key='minioadmin'); print(list(obstore.list(s)))"
```

Expected: `[]` (empty bucket, no error — proves credentials + bucket exist).

- [ ] **Step 4: Smoke-test an end-to-end upload through the API**

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/register -H "Content-Type: application/json" -d '{"email":"smoke@example.com","password":"password123"}' >/dev/null; curl -s -X POST http://localhost:8000/api/v1/auth/login -H "Content-Type: application/x-www-form-urlencoded" -d "username=smoke@example.com&password=password123" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -s -X POST http://localhost:8000/api/v1/uploads/upload -H "Authorization: Bearer $TOKEN" -F "file=@README.md;type=audio/mpeg;filename=fake.mp3"
```

Expected: HTTP 201 JSON containing `"file_path": "<64-hex>.mp3"`. Then verify the object landed in MinIO:

```bash
docker compose exec minio-init sh -c "mc ls local/asr-audio"
```

Expected: one `<checksum>.mp3` object listed.

- [ ] **Step 5: Commit**

```bash
git add docker-compose.yml app/main.py
git commit -m "feat(compose): add MinIO + bucket-init services, gate app startup, wire staging sweep"
```

---

### Task 6: Real-MinIO integration tests

**Files:**
- Create: `tests/test_minio_integration.py`

**Interfaces:**
- Consumes: real MinIO from Task 5's compose stack; `storage.save_upload_file/staged_blob_file/stream_blob/delete_object`; `FakeUploadFile` pattern from Task 2.
- Produces: confidence that signing, stat-dedup, streaming, and deletion behave against real MinIO. Gated behind `RUN_MINIO_TESTS=1`.

- [ ] **Step 1: Write `tests/test_minio_integration.py`**

```python
"""Integration tests against the real MinIO container.

Skipped unless RUN_MINIO_TESTS=1, e.g.:
    docker compose exec -e RUN_MINIO_TESTS=1 app pytest tests/test_minio_integration.py -v

These exercise signing, dedup, streaming, and deletion against real S3
semantics that fakes can't reproduce. They never touch the database.
Run them BEFORE the full suite; afterwards restart the app container
(the full suite drops tables — see CLAUDE.md).
"""
import asyncio
import hashlib
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MINIO_TESTS") != "1",
    reason="Real-MinIO integration tests require RUN_MINIO_TESTS=1",
)


class FakeUploadFile:
    def __init__(self, filename: str, data: bytes, content_type="audio/mpeg"):
        self.filename = filename
        self.content_type = content_type
        self.file = __import__("io").BytesIO(data)


def unique_data(tag: str) -> bytes:
    return f"integration-payload-{tag}-{uuid.uuid4().hex}".encode()


@pytest.mark.asyncio
async def test_put_get_roundtrip():
    from app.services import storage
    data = unique_data("roundtrip")
    result = await storage.save_upload_file(FakeUploadFile("t.mp3", data), "itest-user")
    chunks = []
    async for chunk in await storage.stream_blob(result["file_path"]):
        chunks.append(chunk)
    assert b"".join(chunks) == data
    await storage.delete_object(result["file_path"])
    with pytest.raises(FileNotFoundError):
        await storage.stream_blob(result["file_path"])


@pytest.mark.asyncio
async def test_dedup_single_object():
    from app.services import storage
    data = unique_data("dedup")
    r1 = await storage.save_upload_file(FakeUploadFile("a.flac", data), "u1")
    r2 = await storage.save_upload_file(FakeUploadFile("b.flac", data), "u2")
    assert r1["file_path"] == r2["file_path"]
    await storage.delete_object(r1["file_path"])  # cleanup


@pytest.mark.asyncio
async def test_staged_blob_file_verifies_checksum():
    from types import SimpleNamespace
    from app.services import storage
    data = unique_data("staging")
    result = await storage.save_upload_file(FakeUploadFile("s.ogg", data), "u1")
    blob = SimpleNamespace(
        file_path=result["file_path"],
        stored_filename=result["stored_filename"],
        sha256_checksum=result["checksum"],
    )
    async with storage.staged_blob_file(blob) as path:
        with open(path, "rb") as f:
            assert f.read() == data
    # mismatch case
    bad = SimpleNamespace(file_path=result["file_path"],
                          stored_filename=result["stored_filename"],
                          sha256_checksum="0" * 64)
    with pytest.raises(storage.BlobIntegrityError):
        async with storage.staged_blob_file(bad) as p:
            pass
    await storage.delete_object(result["file_path"])  # cleanup
```

- [ ] **Step 2: Run against the live stack**

```bash
docker compose exec -e RUN_MINIO_TESTS=1 app pytest tests/test_minio_integration.py -v
```

Expected: 3 passed. If connection fails, confirm the stack is up (`docker compose ps`) and `S3_ENDPOINT=http://minio:9000` is set inside the app container.

- [ ] **Step 3: Restart the container**

```bash
docker compose restart app
```

- [ ] **Step 4: Commit**

```bash
git add tests/test_minio_integration.py
git commit -m "test(storage): real-MinIO integration suite gated behind RUN_MINIO_TESTS"
```

---

### Task 7: Documentation and final verification

**Files:**
- Modify: `CLAUDE.md` ("Do Not Re-litigate" list, Commands section)
- Verify only: Swagger, full suite, clean tree

**Interfaces:**
- Consumes: everything shipped in Tasks 1–6.
- Produces: docs reflecting the new standing decisions; Definition-of-Done checklist satisfied.

- [ ] **Step 1: Update CLAUDE.md standing decisions**

In "Do Not Re-litigate":

1. Replace the line `- File path: ./uploads/<user_id>/<uuid>.<ext>.` with:

```markdown
- Audio lives in S3-compatible object storage (MinIO in compose) via the async `obstore` client. Only `app/services/storage.py` knows this: flat content-addressed keys `<sha256>.<ext>` in bucket `$S3_BUCKET` (= `audio_blobs.file_path`), stat-based dedup, stream-through downloads (no presigned URLs), ASR gets a checksum-verified temp file staged by `storage.staged_blob_file()` (context-manager-guaranteed cleanup). Temp files go to `$STAGING_DIR`, swept at startup.
```

2. In the Testing section, add after the "After tests" restart bullet:

```markdown
- Real-MinIO integration tests are opt-in: `docker compose exec -e RUN_MINIO_TESTS=1 app pytest tests/test_minio_integration.py`, then restart the container.
```

- [ ] **Step 2: Leftover-reference sweep**

```bash
grep -rni "upload_dir\|get_file_path\|./uploads\|FileResponse" app/ tests/ docker-compose.yml .env.example
```

Expected: no matches (FileResponse fully replaced by StreamingResponse). Fix anything found.

- [ ] **Step 3: Full suite + restart**

```bash
docker compose exec app pytest -v
docker compose restart app
```

Expected: all PASS, container restarted.

- [ ] **Step 4: Swagger check**

Open `http://localhost:8000/docs` — endpoints unchanged from before this feature (upload 201, download 200 with attachment header). Confirm the download endpoint returns the same schema/headers as documented.

- [ ] **Step 5: Final commit**

```bash
git add CLAUDE.md
git commit -m "docs: record object-storage standing decisions in CLAUDE.md"
```

- [ ] **Step 6: Definition of Done check**

1. Clean-clone boot: `docker compose up` brings up db, minio, minio-init, asr-service, app — verify from a fresh `docker compose down -v && docker compose up -d` (⚠️ `-v` wipes Postgres/MinIO volumes — dev data only; ask before running if unsure).
2. Tests pass in Docker (Steps 3 and Task 6).
3. `/docs` reflects reality (Step 4).
4. `git status` clean; `git log --oneline dev..HEAD` shows only this feature's commits.

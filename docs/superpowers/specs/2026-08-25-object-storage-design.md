# Design: Migrate File Storage from Local Disk to MinIO (S3)

Date: 2026-08-25
Status: Approved (design phase)
Branch: `feat/object-storage`

## Motivation

Replace local filesystem storage (`UPLOAD_DIR/<sha256>.<ext>`) with S3-compatible object storage (MinIO in Docker Compose). Goals: operational robustness (no host bind-mount dependence for user data), portfolio-depth best practice, and a clean storage seam. Not a goal: multi-instance horizontal scaling, provider abstraction, presigned-URL offloading.

## Decisions (settled during brainstorm/grill)

| # | Decision | Choice | Rationale |
|---|----------|--------|-----------|
| 1 | Client library | **obstore** (Rust `object_store` Python bindings) | Native async (tokio) satisfies the fully-async standing decision better than aioboto3; no `aiobotocore` version-pinning chain. Known costs accepted: moto cannot mock it (bypasses botocore), smaller ecosystem, no presigned-URL support (not needed — see #5, #6). |
| 2 | Storage seam | Keep `app/services/storage.py` as the only storage-aware module; swap implementation behind the same boundary | No dual-backend config toggle (YAGNI); keeps call sites readable and unit-testable via monkeypatch. |
| 3 | Audio → ASR path | **A2: stage to temp file, then POST multipart** | `ASRClient.transcribe(path)` and the pinned ASR contract are untouched. Constant memory. True stream pass-through ruled out explicitly: httpx multipart does not accept async iterators. Memory-buffering rejected: RSS scales with concurrency for zero diff savings. |
| 4 | Temp-file cleanup guarantee | Async context manager with `try/finally` unlink | Covers success, ASR 4xx/5xx, connection error, timeout, and `asyncio.CancelledError` (cancellation unwinds through `finally`). Residual SIGKILL case handled by startup sweep of staging dir. |
| 5 | Download endpoint | Stream-through (`StreamingResponse`) | Auth stays in-app, headers identical, frontend unchanged. Presigned redirect rejected as speculative complexity. |
| 6 | ASR fetch model | App-proxied (unchanged contract) | Standing decision pins `POST {ASR_SERVICE_URL}/transcribe` multipart field `file`. |
| 7 | Existing local data | No migration script | Dev-stage, disposable. Cutover documented instead. |
| 8 | Bucket & key layout | One bucket; flat object key `<sha256>.<ext>` = existing `audio_blobs.file_path` value | Zero schema change; `file_path` column semantics become "object key". Sharded prefixes solve an FS problem MinIO doesn't have. |
| 9 | Blob delete lifecycle | Best-effort `delete_async`, WARNING on failure, never fails the DB transaction | Same semantics as current `os.remove` path in `audio_blob_repo.delete_orphan`. |
| 10 | Bucket creation | One-shot `minio-init` compose service using `minio/mc mb --ignore-existing` | Infra bootstrap stays in infra; app never needs bucket-create permission. |
| 11 | Config naming | `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`, plus `STAGING_DIR` | Provider-neutral naming per user decision. `UPLOAD_DIR` removed. |

## Architecture

`app/services/storage.py` remains the only module that knows where bytes live. Its filesystem
implementation is replaced by obstore against MinIO. Consumers change minimally:

- `app/api/v1/endpoints/uploads.py` — upload flow same shape; download streams object body.
- `app/services/request_service._process_transcription_request` — wraps transcription in
  `async with storage.staged_blob_file(...)`.
- `app/db/repositories/audio_blob_repo.delete_orphan` — calls `storage.delete_object(key)`.

No SQLAlchemy schema changes. No Alembic migration. `ASRClient` is untouched.

### storage.py surface

Lazy module-level singleton obstore client built from settings (matches how `settings`
itself works; trivially monkeypatchable; no FastAPI lifespan machinery).

| Member | Behavior |
|--------|----------|
| `_temp_file(suffix)` | Internal async context manager yielding a temp path in `STAGING_DIR`; `finally` unlinks (suppressing `OSError`). Shared by both flows below so temp-file cleanup has exactly one mechanism. |
| `save_upload_file(...)` | Signature unchanged except `upload_dir` removed (the parameter loses its meaning once `UPLOAD_DIR` no longer exists); `user_id` kept for interface compatibility. Runs inside `_temp_file`: streams upload → temp file (aiofiles chunk writes), computes sha256 while streaming, enforces `max_size`. Dedup via object `stat` on key `<checksum><ext>` (replaces `os.path.exists`); skips `put` if present. Sets object content-type when known. Raises `FileSizeExceeded` unchanged; temp file discarded by the context manager in all outcomes. |
| `staged_blob_file(blob)` | Async context manager yielding a temp file path in `STAGING_DIR`: streams object → file via aiofiles; `finally` unlinks. Included in scope: sha256 re-verify against `blob.sha256_checksum` after staging (costs one hash pass over ≤25 MB); mismatch marks the request failed via existing error paths. |
| `stream_blob(key)` | Returns an async byte iterator over the object body; backs the download endpoint's `StreamingResponse`. |
| `delete_object(key)` | Best-effort delete; logs WARNING and returns on failure. |
| `validate_upload(...)` | Unchanged. |
| `FileSizeExceeded` | Unchanged. |

The old `get_file_path` helper disappears (path resolution no longer exists outside storage).

### Data flow

- **Upload:** validate MIME/ext → stream+hash to temp (25 MB cap enforced mid-stream) → stat-dedup → `put s3://$S3_BUCKET/<sha256>.<ext>` → `audio_blobs` get-or-create + `audio_files` create exactly as today.
- **Transcribe:** status → processing → `staged_blob_file(blob)` → `ASRClient.transcribe(path)` → result/error paths unchanged.
- **Download:** auth check → stream object body through `StreamingResponse` with stored mime type and original filename.
- **Delete:** last `AudioFile` removed → blob row deleted → best-effort object delete.

## Error handling

| Failure | Behavior |
|---------|----------|
| MinIO unreachable / put failure at upload | 503 via HTTPException |
| Missing object at download | 404 |
| Missing/staging failure at transcribe | request marked `failed` via existing `update_error` path |
| Staged-file checksum mismatch | request marked `failed`; object presumed corrupt |
| Temp cleanup | guaranteed by context-manager `finally`; startup sweep deletes stale files left by SIGKILL/OOM |

## Docker Compose

- New service `minio`: `minio/minio`, named volume `minio_data`, healthcheck on `/minio/health/live`.
- New one-shot service `minio-init`: `minio/mc` — alias set + `mb --ignore-existing`, depends on minio healthy.
- `app` depends on all three gates, eliminating the boot race where the app serves an upload
  before `minio-init` has created the bucket:
  - `db`: `service_healthy`
  - `minio`: `service_healthy`
  - `minio-init`: `service_completed_successfully`
- Staging dir defaults to `./staging` (covered by the existing repo bind-mount).

## Configuration

New env vars (added to `.env.example`):

```
S3_ENDPOINT=http://minio:9000
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
S3_BUCKET=asr-audio
STAGING_DIR=./staging
```

Removed: `UPLOAD_DIR`.

## Testing

- Unit tests: callers of `storage.py` monkeypatch its functions (the seam makes this trivial). Note: moto is not an option with obstore.
- Integration tests: small suite against the real compose MinIO covering put/get/dedup/delete/staging-cleanup. Runs inside Docker per standing rules.
- Post-test-suite container restart rule unchanged.

## Documentation updates

- CLAUDE.md "Do Not Re-litigate": add object-storage decisions (obstore/MinIO, flat content-addressed keys, stream-through download, app-proxied ASR upload); correct stale `./uploads/<user_id>/<uuid>.<ext>` entry to the object-key scheme.
- `.env.example` updated with new vars.

## Out of scope (explicit)

Data migration tooling, presigned URLs anywhere in the stack, provider abstraction beyond the `storage.py` seam, MinIO lifecycle/policy configuration, TLS/auth hardening of MinIO beyond default compose credentials, multi-bucket or sharded layouts.

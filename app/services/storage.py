import os
import logging
import tempfile
import hashlib
from typing import Tuple, Optional, AsyncIterator
from contextlib import asynccontextmanager, suppress

import aiofiles
import obstore
from obstore.store import S3Store

from app.core.config import settings

logger = logging.getLogger(__name__)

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
                # fakes yield objects exposing to_pybytes(); obstore yields raw bytes
                yield chunk.to_pybytes() if hasattr(chunk, "to_pybytes") else bytes(chunk)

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
            # MinIO in compose serves plain HTTP on a non-localhost hostname;
            # obstore/reqwest rejects http:// without this flag.
            allow_http=True,
        )
        _client = _ObjectStoreClient(store)
    return _client


class FileSizeExceeded(Exception):
    """Raised when an uploaded file exceeds the maximum allowed size."""
    def __init__(self, max_size: int):
        self.max_size = max_size
        super().__init__(
            f"File size exceeds the limit of {max_size // (1024 * 1024)} MB"
        )


class BlobIntegrityError(Exception):
    """Raised when a downloaded blob's SHA256 does not match its expected checksum."""


@asynccontextmanager
async def _temp_file(suffix: str) -> AsyncIterator[str]:
    """
    Yield a temp file path inside STAGING_DIR, guaranteeing unlink on exit.

    Covers success, exceptions, and task cancellation (finally always runs).
    """
    os.makedirs(settings.STAGING_DIR, exist_ok=True)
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


def validate_upload(filename: str, content_type: Optional[str]) -> bool:
    """
    Validates the upload by checking both the MIME type and the file extension.
    Allowed MIME type: starts with "audio/"
    Allowed extensions: .mp3, .wav, .m4a, .ogg, .flac (case-insensitive)

    Clients that don't send a proper MIME type (e.g. curl with
    application/octet-stream or no content_type at all) are accepted
    when the file extension is a valid audio format.
    """
    # Check extension first — the authoritative guard
    allowed_extensions = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
    _, ext = os.path.splitext(filename)
    if ext.lower() not in allowed_extensions:
        return False
    # MIME type check: accept audio/* or generic/unknown types from simple clients.
    # A specific non-audio MIME type (e.g. text/plain) is still rejected.
    if content_type is not None and content_type != "application/octet-stream":
        if not content_type.startswith("audio/"):
            return False
    return True

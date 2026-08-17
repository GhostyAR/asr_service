import os
import logging
import tempfile
import hashlib
from typing import Tuple, Optional
from app.core.config import settings

logger = logging.getLogger(__name__)


class FileSizeExceeded(Exception):
    """Raised when an uploaded file exceeds the maximum allowed size."""
    def __init__(self, max_size: int):
        self.max_size = max_size
        super().__init__(
            f"File size exceeds the limit of {max_size // (1024 * 1024)} MB"
        )


def save_upload_file(upload_file, user_id: str, upload_dir: str, max_size: Optional[int] = None) -> dict:
    """
    Streams the uploaded file to disk using content-addressable storage.

    The file is stored at ``upload_dir/<sha256_checksum>.<ext>``, ensuring that
    identical content is written only once across all users.  Computes the
    SHA256 checksum while streaming to a temporary file on the same filesystem
    (for an atomic rename).  If a file with the same checksum already exists on
    disk, the temp file is discarded (byte-level dedup).

    Enforces an optional ``max_size`` limit during streaming to avoid
    buffering the entire file in memory.

    Args:
        upload_file: A file-like object with ``.filename`` and ``.file``
            attributes (e.g. FastAPI ``UploadFile``).
        user_id: ID of the uploading user (kept for interface compatibility;
            the on-disk path is content-addressable, not per-user).
        upload_dir: Base upload directory.
        max_size: Optional maximum file size in bytes.

    Returns:
        Dictionary with:
            - stored_filename: content-addressable filename (checksum + ext)
            - file_path: relative path from upload_dir (checksum + ext)
            - size: file size in bytes
            - checksum: SHA256 hex digest

    Raises:
        FileSizeExceeded: If the file exceeds ``max_size``.
    """
    original_filename = upload_file.filename
    _, ext = os.path.splitext(original_filename)
    ext = ext.lower()

    os.makedirs(upload_dir, exist_ok=True)
    sha256_hash = hashlib.sha256()
    size = 0

    # Temp file on same filesystem for atomic rename
    temp_fd, temp_path = tempfile.mkstemp(suffix=ext, dir=upload_dir)
    try:
        with os.fdopen(temp_fd, "wb") as f:
            while chunk := upload_file.file.read(1024 * 1024):  # 1 MB chunks
                size += len(chunk)
                if max_size is not None and size > max_size:
                    raise FileSizeExceeded(max_size)
                f.write(chunk)
                sha256_hash.update(chunk)
    except FileSizeExceeded:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise
    except Exception:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
        raise
    finally:
        upload_file.file.seek(0)

    checksum = sha256_hash.hexdigest()
    stored_filename = f"{checksum}{ext}"
    file_path_on_disk = os.path.join(upload_dir, stored_filename)
    relative_file_path = stored_filename  # flat, content-addressable

    # Only write the file if it doesn't already exist (byte-level dedup)
    if not os.path.exists(file_path_on_disk):
        os.rename(temp_path, file_path_on_disk)
    else:
        os.unlink(temp_path)

    return {
        "stored_filename": stored_filename,
        "file_path": relative_file_path,
        "size": size,
        "checksum": checksum,
    }


def get_file_path(file_path: str, upload_dir: str) -> str:
    """
    Returns the absolute path to the stored file given the relative file_path
    (from the database) and the base upload directory.
    The file_path is expected to be relative to upload_dir.
    """
    return os.path.join(upload_dir, file_path)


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

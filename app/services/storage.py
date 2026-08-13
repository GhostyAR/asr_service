import os
import uuid
import hashlib
from typing import Tuple, Optional
from app.core.config import settings


def save_upload_file(upload_file, user_id: str, upload_dir: str) -> dict:
    """
    Streams the uploaded file to disk under upload_dir/<user_id>/ using a UUID+extension naming scheme.
    Creates the user_id subdirectory if it doesn't exist.
    Computes the SHA256 checksum while streaming to avoid reading the file twice.
    Returns a dictionary with:
        - stored_filename: the generated filename (uuid + extension)
        - file_path: the relative path from upload_dir (includes user_id/ prefix)
        - size: the file size in bytes
        - checksum: the SHA256 hex digest
    """
    # Extract the original filename and extension
    original_filename = upload_file.filename
    # Get the extension (including the dot) or empty string if no extension
    _, ext = os.path.splitext(original_filename)
    # Generate a unique stored filename
    stored_filename = f"{uuid.uuid4()}{ext}"
    # Create the user_id subdirectory path
    user_dir = os.path.join(upload_dir, str(user_id))
    os.makedirs(user_dir, exist_ok=True)
    # Full path to the stored file
    file_path_on_disk = os.path.join(user_dir, stored_filename)
    # Relative path from upload_dir (for storage in the database)
    relative_file_path = os.path.join(str(user_id), stored_filename)

    # Initialize SHA256 hash object
    sha256_hash = hashlib.sha256()
    size = 0
    # Stream the file to disk and compute hash
    with open(file_path_on_disk, "wb") as f:
        while chunk := upload_file.file.read(1024 * 1024):  # Read in 1MB chunks
            f.write(chunk)
            sha256_hash.update(chunk)
            size += len(chunk)

    # Reset the file pointer for potential reuse (though not needed here)
    upload_file.file.seek(0)

    return {
        "stored_filename": stored_filename,
        "file_path": relative_file_path,
        "size": size,
        "checksum": sha256_hash.hexdigest(),
    }


def get_file_path(file_path: str, upload_dir: str) -> str:
    """
    Returns the absolute path to the stored file given the relative file_path (from the database)
    and the base upload directory.
    The file_path is expected to be relative to upload_dir and include the user_id subdirectory.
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
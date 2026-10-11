from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from pydantic import BaseModel

from app.api.deps import get_async_db, get_current_user, rate_limit
from app.schemas.user import UserRead
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.repositories.audio_blob_repo import AudioBlobRepository

from app.schemas.audio_file import AudioFileCreate, AudioFileRead
from app.services import storage
from app.services.rate_limiter import RateLimitResult
from app.services.storage import save_upload_file, validate_upload, FileSizeExceeded

router = APIRouter()


class PaginatedAudioFiles(BaseModel):
    """Paginated response for audio file listings."""
    items: List[AudioFileRead]
    total: int
    page: int
    size: int
    pages: int


@router.post(
    "/upload",
    response_model=AudioFileRead,
    status_code=status.HTTP_201_CREATED,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("heavy"))],
)
async def upload_file(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Upload an audio file.
    Validates file size (25 MB limit), MIME type, and extension.
    Stores the file on disk and saves metadata in the database.
    """
    # Validate MIME type and extension
    if not validate_upload(file.filename, file.content_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Only audio files (mp3, wav, m4a, ogg, flac) are allowed.",
        )

    # Save file to disk with content-addressable dedup and streaming size check
    MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB in bytes
    try:
        upload_result = await save_upload_file(
            file, str(current_user.id), max_size=MAX_FILE_SIZE
        )
    except FileSizeExceeded as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception:
        # Storage/obstore failure (e.g., MinIO unreachable) — 503 per design spec
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage service unavailable",
        )

    # Get or create the blob (handles cross-user dedup)
    blob_repo = AudioBlobRepository(db)
    blob = await blob_repo.get_or_create(
        stored_filename=upload_result["stored_filename"],
        file_path=upload_result["file_path"],
        file_size=upload_result["size"],
        mime_type=file.content_type or "",
        sha256_checksum=upload_result["checksum"],
    )

    # Create per-user file record referencing the blob
    repo = AudioFileRepository(db)
    audio_file_create = AudioFileCreate(filename=file.filename)
    audio_file = await repo.create(
        obj_in=audio_file_create,
        user_id=str(current_user.id),
        blob_checksum=upload_result["checksum"],
    )

    return audio_file


@router.get(
    "/files",
    response_model=PaginatedAudioFiles,
    responses={429: {"description": "Rate limit exceeded"}},
    dependencies=[Depends(rate_limit("read"))],
)
async def list_user_files(
    search: Optional[str] = Query(None, description="Search by filename"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    List all uploaded files for the current user with optional search and pagination.
    """
    repo = AudioFileRepository(db)
    files, total = await repo.get_by_user(
        str(current_user.id), search=search, page=page, size=size
    )
    pages = (total + size - 1) // size if total > 0 else 0
    return {
        "items": files,
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
    }


@router.get("/files/{file_id}/download",
            response_class=StreamingResponse,
            responses={429: {"description": "Rate limit exceeded"}})
async def download_file(
    file_id: str,
    rl: Optional[RateLimitResult] = Depends(rate_limit("read")),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Download an audio file by ID.
    """
    repo = AudioFileRepository(db)
    file = await repo.get_by_id(file_id, str(current_user.id))
    if not file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found"
        )
    try:
        stream = await storage.stream_blob(file.blob.file_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found on disk",
        )
    response_headers = {"Content-Disposition": f'attachment; filename="{file.filename}"'}
    if rl is not None:
        response_headers.update(rl.headers())
    return StreamingResponse(
        stream,
        media_type=file.blob.mime_type,
        headers=response_headers,
    )

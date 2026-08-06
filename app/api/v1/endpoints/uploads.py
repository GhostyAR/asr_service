from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.api.deps import get_async_db, get_current_user
from app.schemas.user import UserRead
from app.core.config import settings
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.schemas.audio_file import AudioFileCreate, AudioFileRead
from app.services.storage import save_upload_file, validate_upload

router = APIRouter()


@router.post("/upload", response_model=AudioFileRead, status_code=status.HTTP_201_CREATED)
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
    # Validate file size (25 MB limit)
    MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB in bytes
    contents = await file.read()
    file_size = len(contents)
    if file_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File size exceeds the limit of {MAX_FILE_SIZE // (1024*1024)} MB",
        )
    # Reset file pointer for later use
    await file.seek(0)

    # Validate MIME type and extension
    if not validate_upload(file.filename, file.content_type):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Only audio files (mp3, wav, m4a, ogg, flac) are allowed.",
        )

    # Save file to disk and compute checksum
    upload_result = save_upload_file(file, str(current_user.id), settings.UPLOAD_DIR)
    stored_filename = upload_result["stored_filename"]
    file_path = upload_result["file_path"]
    size = upload_result["size"]
    checksum = upload_result["checksum"]

    # Save metadata to database via repository
    repo = AudioFileRepository(db)
    audio_file_create = AudioFileCreate(filename=file.filename)
    audio_file = await repo.create(
        obj_in=audio_file_create,
        user_id=str(current_user.id),
        stored_filename=stored_filename,
        file_path=file_path,
        mime_type=file.content_type,
        file_size=size,
        sha256_checksum=checksum,
    )

    return audio_file


@router.get("/files", response_model=List[AudioFileRead])
async def list_user_files(
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    List all uploaded files for the current user.
    """
    repo = AudioFileRepository(db)
    files = await repo.get_by_user(str(current_user.id))
    return files
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from app.api.deps import get_async_db, get_current_user
from app.core.config import settings
from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.schemas.transcription_request import TranscriptionRequestCreate, TranscriptionRequestRead
from app.services.request_service import submit_transcription_request
from app.schemas.user import UserRead

router = APIRouter()


@router.post("/", response_model=TranscriptionRequestRead, status_code=status.HTTP_201_CREATED)
async def submit_transcription_request_endpoint(
    background_tasks: BackgroundTasks,
    audio_file_id: str = Body(..., embed=True),  # Comes from JSON body
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Submit a transcription request for an audio file.
    """
    request_id = await submit_transcription_request(
        background_tasks=background_tasks,
        session=db,
        user_id=str(current_user.id),
        audio_file_id=audio_file_id,
    )

    # Get the created request to return it
    repo = TranscriptionRequestRepository(db)
    request = await repo.get(request_id)
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found"
        )

    return request


@router.get("/{request_id}", response_model=TranscriptionRequestRead)
async def get_transcription_request(
    request_id: str,
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Get a transcription request by ID.
    """
    repo = TranscriptionRequestRepository(db)
    request = await repo.get_by_id_and_user(request_id, str(current_user.id))
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found or access denied"
        )
    return request


@router.get("/", response_model=List[TranscriptionRequestRead])
async def list_transcription_requests(
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
    # In practice would add query parameters for search, filtering, pagination
):
    """
    List transcription requests for the current user.
    """
    repo = TranscriptionRequestRepository(db)
    requests = await repo.get_by_user(str(current_user.id))
    return requests
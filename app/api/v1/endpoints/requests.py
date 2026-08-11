from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, status, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from pydantic import BaseModel

from app.api.deps import get_async_db, get_current_user
from app.core.config import settings
from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.schemas.transcription_request import TranscriptionRequestCreate, TranscriptionRequestRead
from app.services.request_service import submit_transcription_request
from app.schemas.user import UserRead

router = APIRouter()


class PaginatedTranscriptionRequests(BaseModel):
    """Paginated response for transcription request listings."""
    items: List[TranscriptionRequestRead]
    total: int
    page: int
    size: int
    pages: int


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


@router.get("/", response_model=PaginatedTranscriptionRequests)
async def list_transcription_requests(
    search: Optional[str] = Query(None, description="Search by stored filename"),
    status: Optional[str] = Query(None, description="Filter by status (e.g. failed, completed, pending, processing)"),
    audio_file_id: Optional[str] = Query(None, description="Filter by audio file ID"),
    page: int = Query(1, ge=1, description="Page number"),
    size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    List transcription requests for the current user with optional search, status filter, and pagination.
    """
    valid_statuses = {"pending", "processing", "completed", "failed"}
    if status and status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Must be one of: {', '.join(valid_statuses)}"
        )
    repo = TranscriptionRequestRepository(db)
    requests, total = await repo.get_by_user(
        str(current_user.id),
        search=search,
        status=status,
        audio_file_id=audio_file_id,
        page=page,
        size=size,
    )
    pages = (total + size - 1) // size if total > 0 else 0
    return {
        "items": requests,
        "total": total,
        "page": page,
        "size": size,
        "pages": pages,
    }


@router.post("/{request_id}/retry", response_model=TranscriptionRequestRead, status_code=status.HTTP_201_CREATED)
async def retry_transcription_request(
    request_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Retry a transcription request that has failed or completed.
    Creates a new transcription request and submits it for processing.
    """
    repo = TranscriptionRequestRepository(db)
    request = await repo.get_by_id_and_user(request_id, str(current_user.id))
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found or access denied"
        )
    if request.status not in ("failed", "completed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot retry transcription request with status '{request.status}'. Only 'failed' or 'completed' requests can be retried."
        )

    # Get the associated audio file to re-submit
    audio_repo = AudioFileRepository(db)
    audio_file = await audio_repo.get(request.audio_file_id)
    if not audio_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Associated audio file not found"
        )

    # Submit a new transcription request
    new_request_id = await submit_transcription_request(
        background_tasks=background_tasks,
        session=db,
        user_id=str(current_user.id),
        audio_file_id=str(request.audio_file_id),
    )

    new_request = await repo.get(new_request_id)
    if not new_request:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve the new transcription request"
        )
    return new_request


@router.get("/{request_id}/download")
async def download_transcription(
    request_id: str,
    db: AsyncSession = Depends(get_async_db),
    current_user: UserRead = Depends(get_current_user),
):
    """
    Download the transcription result as a plain-text file.
    Only available for completed requests that have result_text.
    """
    repo = TranscriptionRequestRepository(db)
    request = await repo.get_by_id_and_user(request_id, str(current_user.id))
    if not request:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription request not found or access denied"
        )
    if request.status != "completed" or not request.result_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No transcription result available for download"
        )
    filename = f"transcription-{str(request_id)[:8]}.txt"
    return Response(
        content=request.result_text,
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
import logging
from typing import Optional
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.services.asr_client import ASRClient
from app.core.config import settings
from app.schemas.transcription_request import TranscriptionRequestCreate
from app.db.session import AsyncSessionLocal
from app.services import storage

logger = logging.getLogger(__name__)


async def submit_transcription_request(
    background_tasks: BackgroundTasks,
    session: AsyncSession,
    user_id: str,
    audio_file_id: str,
) -> str:
    """
    Submit a transcription request and schedule background processing.

    Args:
        background_tasks: FastAPI BackgroundTasks instance
        session: Database session
        user_id: ID of the user submitting the request
        audio_file_id: ID of the audio file to transcribe

    Returns:
        The ID of the created transcription request
    """
    # Verify the audio file belongs to the user
    audio_file_repo = AudioFileRepository(session)
    audio_file = await audio_file_repo.get_by_id_and_user(audio_file_id, user_id)
    if not audio_file:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=404,
            detail="Audio file not found or access denied"
        )

    # Create transcription request record
    request_repo = TranscriptionRequestRepository(session)
    transcription_request = await request_repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=audio_file_id),
        user_id=user_id,
        audio_file_id=audio_file_id,
        stored_filename=audio_file.stored_filename,
        file_path=audio_file.file_path,
        mime_type=audio_file.mime_type,
        file_size=audio_file.file_size,
        sha256_checksum=audio_file.sha256_checksum,
    )

    # Schedule background task for processing
    background_tasks.add_task(
        _process_transcription_request,
        request_id=str(transcription_request.id),
        user_id=user_id,
        audio_file_id=audio_file_id,
    )

    return str(transcription_request.id)


async def _process_transcription_request(
    request_id: str,
    user_id: str,
    audio_file_id: str,
):
    """
    Background task to process a transcription request.

    Args:
        request_id: ID of the transcription request to process
        user_id: ID of the user who submitted the request
        audio_file_id: ID of the audio file to transcribe
    """
    # Create a new database session for this background task
    async with AsyncSessionLocal() as session:
        logger.info(f"Processing transcription request {request_id}")

        # Update status to processing
        request_repo = TranscriptionRequestRepository(session)
        await request_repo.update_status(request_id, "processing", user_id)

        try:
            # Get file path from storage
            audio_file_repo = AudioFileRepository(session)
            audio_file = await audio_file_repo.get_by_id_and_user(audio_file_id, user_id)
            if not audio_file:
                logger.error(f"Audio file {audio_file_id} not found for user {user_id}")
                await request_repo.update_error(request_id, "Audio file not found", user_id)
                return

            # Get absolute file path
            file_path = storage.get_file_path(audio_file.file_path, settings.UPLOAD_DIR)

            # Initialize ASR client
            asr_client = ASRClient()
            try:
                # Transcribe the audio file
                result = await asr_client.transcribe(file_path)
                # Update request with result
                await request_repo.update_result(request_id, result, user_id)
                logger.info(f"Completed transcription request {request_id}")
            finally:
                await asr_client.close()

        except Exception as e:
            logger.error(f"Failed to process transcription request {request_id}: {e}")
            await request_repo.update_error(request_id, str(e), user_id)
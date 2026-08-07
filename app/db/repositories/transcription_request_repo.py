from typing import Optional, List
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.transcription_request import TranscriptionRequest
from app.schemas.transcription_request import TranscriptionRequestCreate


class TranscriptionRequestRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, id: str) -> Optional[TranscriptionRequest]:
        result = await self.db.execute(
            select(TranscriptionRequest).where(TranscriptionRequest.id == id)
        )
        return result.scalar_one_or_none()

    async def get_by_user(self, user_id: str) -> List[TranscriptionRequest]:
        result = await self.db.execute(
            select(TranscriptionRequest).where(TranscriptionRequest.user_id == user_id)
        )
        return result.scalars().all()

    async def get_by_id_and_user(self, id: str, user_id: str) -> Optional[TranscriptionRequest]:
        result = await self.db.execute(
            select(TranscriptionRequest).where(
                TranscriptionRequest.id == id,
                TranscriptionRequest.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def get_by_audio_file(self, audio_file_id: str) -> List[TranscriptionRequest]:
        result = await self.db.execute(
            select(TranscriptionRequest).where(TranscriptionRequest.audio_file_id == audio_file_id)
        )
        return result.scalars().all()

    async def create(
        self,
        obj_in: TranscriptionRequestCreate,
        user_id: str,
        audio_file_id: str,
        stored_filename: str,
        file_path: str,
        mime_type: str,
        file_size: int,
        sha256_checksum: str,
    ) -> TranscriptionRequest:
        db_obj = TranscriptionRequest(
            user_id=user_id,
            audio_file_id=audio_file_id,
            stored_filename=stored_filename,
            file_path=file_path,
            mime_type=mime_type,
            file_size=file_size,
            sha256_checksum=sha256_checksum,
        )
        self.db.add(db_obj)
        await self.db.commit()
        await self.db.refresh(db_obj)
        return db_obj

    async def update_status(
        self,
        id: str,
        status: str,
        user_id: Optional[str] = None
    ) -> Optional[TranscriptionRequest]:
        request = await self.get_by_id_and_user(id, user_id) if user_id else await self.get(id)
        if request:
            request.status = status
            request.updated_at = func.now()
            await self.db.commit()
            await self.db.refresh(request)
        return request

    async def update_result(
        self,
        id: str,
        result_text: str,
        user_id: Optional[str] = None
    ) -> Optional[TranscriptionRequest]:
        request = await self.get_by_id_and_user(id, user_id) if user_id else await self.get(id)
        if request:
            request.result_text = result_text
            request.status = "completed"
            request.completed_at = func.now()
            request.updated_at = func.now()
            await self.db.commit()
            await self.db.refresh(request)
        return request

    async def update_error(
        self,
        id: str,
        error_message: str,
        user_id: Optional[str] = None
    ) -> Optional[TranscriptionRequest]:
        request = await self.get_by_id_and_user(id, user_id) if user_id else await self.get(id)
        if request:
            request.error_message = error_message
            request.status = "failed"
            request.updated_at = func.now()
            await self.db.commit()
            await self.db.refresh(request)
        return request
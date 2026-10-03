import uuid
from typing import Optional, List, Tuple
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.transcription_request import TranscriptionRequest
from app.db.models.audio_file import AudioFile
from app.schemas.transcription_request import TranscriptionRequestCreate


class TranscriptionRequestRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, id: str) -> Optional[TranscriptionRequest]:
        try:
            id_uuid = uuid.UUID(str(id))
        except (ValueError, AttributeError, TypeError):
            return None
        result = await self.db.execute(
            select(TranscriptionRequest)
            .options(selectinload(TranscriptionRequest.audio_file).selectinload(AudioFile.blob))
            .where(TranscriptionRequest.id == id_uuid)
        )
        return result.scalar_one_or_none()

    async def get_by_user_simple(self, user_id: str) -> List[TranscriptionRequest]:
        result = await self.db.execute(
            select(TranscriptionRequest)
            .options(selectinload(TranscriptionRequest.audio_file).selectinload(AudioFile.blob))
            .where(TranscriptionRequest.user_id == user_id)
        )
        return result.scalars().all()

    async def get_by_user(
        self,
        user_id: str,
        search: Optional[str] = None,
        status: Optional[str] = None,
        audio_file_id: Optional[str] = None,
        page: int = 1,
        size: int = 10,
    ) -> Tuple[List[TranscriptionRequest], int]:
        try:
            user_id_uuid = uuid.UUID(str(user_id))
        except (ValueError, AttributeError, TypeError):
            return [], 0
        query = select(TranscriptionRequest).where(TranscriptionRequest.user_id == user_id_uuid)
        if audio_file_id:
            try:
                audio_file_id_uuid = uuid.UUID(str(audio_file_id))
            except (ValueError, AttributeError, TypeError):
                return [], 0
            query = query.where(TranscriptionRequest.audio_file_id == audio_file_id_uuid)
        if search:
            query = (
                query.join(TranscriptionRequest.audio_file)
                .where(
                    or_(
                        AudioFile.filename.ilike(f"%{search}%"),
                        TranscriptionRequest.result_text.ilike(f"%{search}%"),
                    )
                )
            )
        if status:
            query = query.where(TranscriptionRequest.status == status)
        total = await self.db.execute(
            select(func.count()).select_from(query.subquery())
        )
        result = await self.db.execute(
            query.options(selectinload(TranscriptionRequest.audio_file).selectinload(AudioFile.blob))
            .order_by(TranscriptionRequest.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return result.scalars().all(), total.scalar_one()

    async def get_statuses_by_user(
        self,
        user_id: str,
        search: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        size: int = 10,
    ) -> List[Tuple[str, str]]:
        """
        Return (id, status) pairs for one page of the user's requests.

        Selects only the id and status columns — no relationship loading — so the
        polling endpoint stays cheap. Filtering, ordering and pagination mirror
        ``get_by_user`` exactly, so the pair set changes whenever the visible row
        set or any visible status changes.
        """
        try:
            user_id_uuid = uuid.UUID(str(user_id))
        except (ValueError, AttributeError, TypeError):
            return []
        query = select(TranscriptionRequest.id, TranscriptionRequest.status).where(
            TranscriptionRequest.user_id == user_id_uuid
        )
        if search:
            query = (
                query.join(TranscriptionRequest.audio_file)
                .where(
                    or_(
                        AudioFile.filename.ilike(f"%{search}%"),
                        TranscriptionRequest.result_text.ilike(f"%{search}%"),
                    )
                )
            )
        if status:
            query = query.where(TranscriptionRequest.status == status)
        result = await self.db.execute(
            query.order_by(TranscriptionRequest.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return [(str(row.id), row.status) for row in result.all()]

    async def get_by_id_and_user(self, id: str, user_id: str) -> Optional[TranscriptionRequest]:
        try:
            id_uuid = uuid.UUID(str(id))
            user_id_uuid = uuid.UUID(str(user_id))
        except (ValueError, AttributeError, TypeError):
            return None
        result = await self.db.execute(
            select(TranscriptionRequest)
            .options(selectinload(TranscriptionRequest.audio_file).selectinload(AudioFile.blob))
            .where(
                TranscriptionRequest.id == id_uuid,
                TranscriptionRequest.user_id == user_id_uuid
            )
        )
        return result.scalar_one_or_none()

    async def get_by_audio_file(self, audio_file_id: str) -> List[TranscriptionRequest]:
        try:
            audio_file_id_uuid = uuid.UUID(str(audio_file_id))
        except (ValueError, AttributeError, TypeError):
            return []
        result = await self.db.execute(
            select(TranscriptionRequest)
            .options(selectinload(TranscriptionRequest.audio_file).selectinload(AudioFile.blob))
            .where(TranscriptionRequest.audio_file_id == audio_file_id_uuid)
        )
        return result.scalars().all()

    async def create(
        self,
        obj_in: TranscriptionRequestCreate,
        user_id: str,
        audio_file_id: str,
    ) -> TranscriptionRequest:
        db_obj = TranscriptionRequest(
            user_id=user_id,
            audio_file_id=audio_file_id,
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

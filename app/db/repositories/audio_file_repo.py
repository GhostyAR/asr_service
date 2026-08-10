import uuid
from typing import Optional, List, Tuple

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audio_file import AudioFile
from app.schemas.audio_file import AudioFileCreate


class AudioFileRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, id: str) -> Optional[AudioFile]:
        result = await self.db.execute(select(AudioFile).where(AudioFile.id == id))
        return result.scalar_one_or_none()

    async def get_by_user(
        self, user_id: str, search: Optional[str] = None, page: int = 1, size: int = 10
    ) -> Tuple[List[AudioFile], int]:
        query = select(AudioFile).where(AudioFile.user_id == user_id)
        if search:
            query = query.where(AudioFile.filename.ilike(f"%{search}%"))
        total = await self.db.execute(
            select(func.count()).select_from(query.subquery())
        )
        result = await self.db.execute(
            query.order_by(AudioFile.uploaded_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        return result.scalars().all(), total.scalar_one()

    async def get_by_id(self, id: str, user_id: str) -> Optional[AudioFile]:
        try:
            id_uuid = uuid.UUID(str(id))
            user_id_uuid = uuid.UUID(str(user_id))
        except (ValueError, AttributeError, TypeError):
            return None
        result = await self.db.execute(
            select(AudioFile).where(AudioFile.id == id_uuid, AudioFile.user_id == user_id_uuid)
        )
        return result.scalar_one_or_none()

    async def get_by_checksum(self, user_id: str, sha256_checksum: str) -> Optional[AudioFile]:
        result = await self.db.execute(
            select(AudioFile).where(
                AudioFile.user_id == user_id,
                AudioFile.sha256_checksum == sha256_checksum
            )
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        obj_in: AudioFileCreate,
        user_id: str,
        stored_filename: str,
        file_path: str,
        mime_type: str,
        file_size: int,
        sha256_checksum: str,
    ) -> AudioFile:
        db_obj = AudioFile(
            user_id=user_id,
            filename=obj_in.filename,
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

    async def delete(self, id: str, user_id: str) -> bool:
        obj = await self.get_by_id(id, user_id)
        if obj:
            await self.db.delete(obj)
            await self.db.commit()
            return True
        return False
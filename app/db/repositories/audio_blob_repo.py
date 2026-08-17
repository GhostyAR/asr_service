import logging
import os
from typing import Optional

from sqlalchemy import select, func, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audio_blob import AudioBlob

logger = logging.getLogger(__name__)


class AudioBlobRepository:
    """Repository for content-addressable audio blob metadata."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, checksum: str) -> Optional[AudioBlob]:
        """Retrieve a blob by its SHA-256 checksum."""
        result = await self.db.execute(
            select(AudioBlob).where(AudioBlob.sha256_checksum == checksum)
        )
        return result.scalar_one_or_none()

    async def get_or_create(
        self,
        stored_filename: str,
        file_path: str,
        file_size: int,
        mime_type: str,
        sha256_checksum: str,
    ) -> AudioBlob:
        """Get an existing blob by checksum, or create a new one.

        Uses PostgreSQL ON CONFLICT DO NOTHING so concurrent uploads of
        identical content do not raise IntegrityError.
        """
        stmt = pg_insert(AudioBlob).values(
            sha256_checksum=sha256_checksum,
            stored_filename=stored_filename,
            file_path=file_path,
            file_size=file_size,
            mime_type=mime_type,
        ).on_conflict_do_nothing()
        await self.db.execute(stmt)
        await self.db.flush()
        # Retrieve the (new or existing) row
        blob = await self.get(sha256_checksum)
        if blob is None:
            logger.warning(
                "Blob %s not found after upsert — retrying", sha256_checksum
            )
            for _ in range(3):
                blob = await self.get(sha256_checksum)
                if blob is not None:
                    break
            if blob is None:
                raise RuntimeError(
                    f"Failed to upsert blob with checksum {sha256_checksum}"
                )
        return blob

    async def get_reference_count(self, checksum: str) -> int:
        """Count how many AudioFile rows reference this blob checksum."""
        from app.db.models.audio_file import AudioFile
        result = await self.db.execute(
            select(func.count())
            .select_from(AudioFile)
            .where(AudioFile.blob_checksum == checksum)
        )
        return result.scalar_one()

    async def delete(self, checksum: str) -> bool:
        """Delete a blob row by checksum and its physical file.

        Only removes the physical file when no other AudioFile rows
        reference this blob (checked via get_reference_count()).
        """
        blob = await self.get(checksum)
        if not blob:
            return False
        ref_count = await self.get_reference_count(checksum)
        await self.db.delete(blob)
        await self.db.commit()
        # Only delete the physical file when no references remain
        if ref_count == 0:
            from app.services import storage
            from app.core.config import settings
            abs_path = storage.get_file_path(blob.file_path, settings.UPLOAD_DIR)
            try:
                if os.path.exists(abs_path):
                    os.remove(abs_path)
            except OSError as e:
                logger.warning("Could not delete physical file %s: %s", abs_path, e)
        else:
            logger.info(
                "Blob %s still has %d references — keeping physical file", checksum, ref_count
            )
        return True

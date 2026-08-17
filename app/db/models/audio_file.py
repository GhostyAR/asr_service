import uuid
from datetime import datetime
from typing import List, TYPE_CHECKING

from sqlalchemy import DateTime, String, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.audio_blob import AudioBlob
    from app.db.models.user import User
    from app.db.models.transcription_request import TranscriptionRequest


class AudioFile(Base):
    __tablename__ = "audio_files"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String, nullable=False)
    blob_checksum: Mapped[str] = mapped_column(
        String, ForeignKey("audio_blobs.sha256_checksum"), nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="audio_files")
    blob: Mapped["AudioBlob"] = relationship("AudioBlob", back_populates="audio_files")
    transcription_requests: Mapped[List["TranscriptionRequest"]] = relationship(
        "TranscriptionRequest", back_populates="audio_file", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<AudioFile id={self.id} user_id={self.user_id} filename={self.filename}>"

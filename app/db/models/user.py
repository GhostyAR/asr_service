import uuid
from datetime import datetime
from typing import List

from sqlalchemy import Boolean, Column, DateTime, String, func, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    audio_files: Mapped[List["AudioFile"]] = relationship(
        "AudioFile", back_populates="user", cascade="all, delete-orphan"
    )
    transcription_requests: Mapped[List["TranscriptionRequest"]] = relationship(
        "TranscriptionRequest", back_populates="user", lazy="selectin"
    )

    @property
    def is_authenticated(self) -> bool:
        """Whether this user is authenticated (always True for User instances)."""
        return True

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email}>"
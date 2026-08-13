import uuid
from datetime import datetime
from typing import List, TYPE_CHECKING

from sqlalchemy import Integer, String, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.audio_file import AudioFile


class AudioBlob(Base):
    """Content-addressable audio blob metadata.

    Physical files are stored once on disk and shared across users.
    The sha256_checksum serves as both the primary key and the content address.
    """

    __tablename__ = "audio_blobs"

    sha256_checksum: Mapped[str] = mapped_column(String, primary_key=True)
    stored_filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)

    # Relationship: one blob → many user file records
    audio_files: Mapped[List["AudioFile"]] = relationship(
        "AudioFile", back_populates="blob", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<AudioBlob checksum={self.sha256_checksum} size={self.file_size}>"

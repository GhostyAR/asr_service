"""
Pydantic schemas for audio file metadata.
"""
from pydantic import BaseModel, ConfigDict, UUID4, computed_field, Field
from typing import Optional, Any
from datetime import datetime


class AudioFileCreate(BaseModel):
    """Schema for creating an audio file record."""
    filename: str = Field(..., description="Original filename of the uploaded audio file.")


class AudioFileRead(BaseModel):
    """Schema for reading audio file data (response model)."""
    id: UUID4 = Field(..., description="Unique identifier for the audio file.")
    filename: str = Field(..., description="Original filename of the audio file.")
    blob_checksum: str = Field(
        ..., description="SHA-256 checksum serving as content address."
    )
    uploaded_at: datetime = Field(..., description="Timestamp of upload.")

    # The blob relationship is populated via from_attributes but excluded from
    # the serialized response. Computed fields below flatten its attributes so
    # the frontend API contract is unchanged.
    blob: Optional[Any] = Field(default=None, exclude=True, repr=False)

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def stored_filename(self) -> Optional[str]:
        """Content-addressable filename sourced from AudioBlob."""
        if self.blob is None:
            return None
        return self.blob.stored_filename

    @computed_field
    @property
    def file_path(self) -> Optional[str]:
        """Relative file path on disk sourced from AudioBlob."""
        if self.blob is None:
            return None
        return self.blob.file_path

    @computed_field
    @property
    def file_size(self) -> Optional[int]:
        """File size in bytes sourced from AudioBlob."""
        if self.blob is None:
            return None
        return self.blob.file_size

    @computed_field
    @property
    def mime_type(self) -> Optional[str]:
        """MIME type of the audio file sourced from AudioBlob."""
        if self.blob is None:
            return None
        return self.blob.mime_type

    @computed_field
    @property
    def sha256_checksum(self) -> str:
        """Alias for blob_checksum (content address)."""
        return self.blob_checksum

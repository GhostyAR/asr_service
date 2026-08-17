from pydantic import BaseModel, ConfigDict, UUID4, computed_field, Field
from datetime import datetime
from typing import Optional, Any


class AudioFileCreate(BaseModel):
    filename: str


class AudioFileRead(BaseModel):
    id: UUID4
    filename: str
    blob_checksum: str
    uploaded_at: datetime

    # The blob relationship is populated via from_attributes but excluded from
    # the serialized response. Computed fields below flatten its attributes so
    # the frontend API contract is unchanged.
    blob: Optional[Any] = Field(default=None, exclude=True, repr=False)

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def stored_filename(self) -> Optional[str]:
        """From AudioBlob via the blob relationship."""
        if self.blob is None:
            return None
        return self.blob.stored_filename

    @computed_field
    @property
    def file_path(self) -> Optional[str]:
        """From AudioBlob via the blob relationship."""
        if self.blob is None:
            return None
        return self.blob.file_path

    @computed_field
    @property
    def file_size(self) -> Optional[int]:
        """From AudioBlob via the blob relationship."""
        if self.blob is None:
            return None
        return self.blob.file_size

    @computed_field
    @property
    def mime_type(self) -> Optional[str]:
        """From AudioBlob via the blob relationship."""
        if self.blob is None:
            return None
        return self.blob.mime_type

    @computed_field
    @property
    def sha256_checksum(self) -> str:
        """Alias for blob_checksum (content address)."""
        return self.blob_checksum

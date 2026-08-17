from pydantic import BaseModel, ConfigDict, UUID4, computed_field, Field
from typing import Optional, Any
from datetime import datetime


class TranscriptionRequestCreate(BaseModel):
    audio_file_id: UUID4


class TranscriptionRequestRead(BaseModel):
    id: UUID4
    user_id: UUID4
    audio_file_id: UUID4
    status: str  # In practice would use Literal but keeping simple for now
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None
    result_text: Optional[str] = None
    error_message: Optional[str] = None

    # The audio_file relationship (with its blob) is populated via from_attributes
    # but excluded from the serialized response. The stored_filename computed
    # field below navigates audio_file → blob → stored_filename.
    audio_file: Optional[Any] = Field(default=None, exclude=True, repr=False)

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def stored_filename(self) -> Optional[str]:
        """Sourced from audio_file.blob.stored_filename instead of a denormalized column."""
        if self.audio_file is None or self.audio_file.blob is None:
            return None
        return self.audio_file.blob.stored_filename

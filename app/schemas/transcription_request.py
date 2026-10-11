"""
Pydantic schemas for transcription request lifecycle.
"""
from pydantic import BaseModel, ConfigDict, UUID4, computed_field, Field
from typing import Optional, Any
from datetime import datetime


class TranscriptionRequestCreate(BaseModel):
    """Schema for creating a transcription request."""
    audio_file_id: UUID4 = Field(
        ..., description="ID of the audio file to transcribe."
    )


class TranscriptionRequestRead(BaseModel):
    """Schema for reading transcription request data (response model)."""
    id: UUID4 = Field(..., description="Unique identifier for the transcription request.")
    user_id: UUID4 = Field(..., description="ID of the user who submitted the request.")
    audio_file_id: UUID4 = Field(..., description="ID of the associated audio file.")
    status: str = Field(
        ..., description="Current status: pending, processing, completed, or failed."
    )
    created_at: datetime = Field(..., description="Timestamp of request creation.")
    updated_at: datetime = Field(..., description="Timestamp of last status update.")
    completed_at: Optional[datetime] = Field(
        default=None, description="Timestamp when processing completed (or failed)."
    )
    result_text: Optional[str] = Field(
        default=None, description="Transcribed text, available when status is 'completed'."
    )
    error_message: Optional[str] = Field(
        default=None, description="Error message, available when status is 'failed'."
    )

    # The audio_file relationship (with its blob) is populated via from_attributes
    # but excluded from the serialized response. The stored_filename computed
    # field below navigates audio_file → filename.
    audio_file: Optional[Any] = Field(default=None, exclude=True, repr=False)

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def stored_filename(self) -> Optional[str]:
        """Sourced from audio_file.filename instead of a denormalized column."""
        if self.audio_file is None:
            return None
        return self.audio_file.filename


class TranscriptionRequestStatusRead(BaseModel):
    """Minimal status projection for the dashboard polling endpoint.

    Deliberately excludes filename, result text and error message so each poll
    transfers only what is needed to detect a change in the visible row set.
    """

    id: UUID4 = Field(..., description="ID of the transcription request.")
    status: str = Field(
        ..., description="Current status: pending, processing, completed, or failed."
    )

    model_config = ConfigDict(from_attributes=True)

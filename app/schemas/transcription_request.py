from pydantic import BaseModel, ConfigDict, UUID4
from typing import Optional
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
    stored_filename: str

    model_config = ConfigDict(from_attributes=True)
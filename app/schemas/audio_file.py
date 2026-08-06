from pydantic import BaseModel, ConfigDict, UUID4
from typing import Optional
from datetime import datetime


class AudioFileCreate(BaseModel):
    filename: str


class AudioFileRead(BaseModel):
    id: UUID4
    filename: str
    stored_filename: str
    file_path: str
    uploaded_at: datetime
    mime_type: str
    file_size: int
    sha256_checksum: str

    model_config = ConfigDict(from_attributes=True)
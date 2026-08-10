"""Mock ASR service — returns a constant transcription for testing.

This is a temporary placeholder so the main application can be exercised
end-to-end without a real ASR backend.  Replace/remove once the real
ASR service is available.
"""

import logging

from fastapi import FastAPI, UploadFile
from pydantic_settings import BaseSettings

logger = logging.getLogger("uvicorn.error")

app = FastAPI(title="Mock ASR Service", version="0.1.0")


class Settings(BaseSettings):
    mock_text: str = "hello world"

    class Config:
        env_prefix = "MOCK_ASR_"


settings = Settings()


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/transcribe")
async def transcribe(file: UploadFile):
    """Return the mocked transcription text regardless of input."""
    logger.info(f"Mock ASR received file: {file.filename}")
    return {"text": settings.mock_text}

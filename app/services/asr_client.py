import logging
from typing import Optional
import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)


class ASRClient:
    def __init__(self, timeout: Optional[float] = None):
        self.timeout = timeout or settings.ASR_TIMEOUT_SECONDS
        self.client = httpx.AsyncClient(timeout=self.timeout)

    async def transcribe(self, audio_file_path: str) -> str:
        """
        Send audio file to ASR service for transcription.

        Args:
            audio_file_path: Absolute path to the audio file

        Returns:
            Transcribed text from the ASR service

        Raises:
            ASRServiceError: If the ASR service returns an error
            ASRTimeoutError: If the request times out
            ASRConnectionError: If there's a connection issue
        """
        try:
            with open(audio_file_path, "rb") as audio_file:
                files = {"file": audio_file}
                response = await self.client.post(
                    f"{settings.ASR_SERVICE_URL}/transcribe",
                    files=files
                )

            if response.status_code == 200:
                result = response.json()
                return result.get("text", "")
            else:
                logger.error(f"ASR service error: {response.status_code} - {response.text}")
                raise Exception(f"ASR service returned status {response.status_code}")

        except httpx.TimeoutException as e:
            logger.error(f"ASR service timeout: {e}")
            raise Exception("ASR service request timed out")
        except httpx.RequestError as e:
            logger.error(f"ASR service connection error: {e}")
            raise Exception(f"ASR service connection error: {str(e)}")
        except Exception as e:
            logger.error(f"ASR service unexpected error: {e}")
            raise Exception(f"ASR service error: {str(e)}")

    async def close(self):
        await self.client.aclose()
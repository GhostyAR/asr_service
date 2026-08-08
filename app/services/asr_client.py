import logging
from typing import Optional
import httpx
import asyncio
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
        # Retry logic with exponential backoff (1s, 2s delays)
        # Retries on connection errors, timeouts, and 5xx HTTP errors
        # No retry on 4xx errors (client errors)
        max_retries = 2
        base_delay = 1  # seconds

        for attempt in range(max_retries + 1):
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
                elif 400 <= response.status_code < 500:
                    # Don't retry on 4xx errors (client errors)
                    logger.error(f"ASR service client error: {response.status_code} - {response.text}")
                    raise Exception(f"ASR service returned status {response.status_code}")
                else:
                    # 5xx errors - retry if we have attempts left
                    if attempt < max_retries:
                        delay = base_delay * (2 ** attempt)  # Exponential backoff: 1s, 2s
                        logger.warning(f"ASR service server error: {response.status_code} - {response.text}. Retrying in {delay}s...")
                        await asyncio.sleep(delay)
                        continue
                    else:
                        logger.error(f"ASR service server error: {response.status_code} - {response.text}")
                        raise Exception(f"ASR service returned status {response.status_code}")

            except (httpx.TimeoutException, httpx.RequestError) as e:
                # Retry on connection errors and timeouts
                if attempt < max_retries:
                    delay = base_delay * (2 ** attempt)  # Exponential backoff: 1s, 2s
                    logger.warning(f"ASR service connection error: {str(e)}. Retrying in {delay}s...")
                    await asyncio.sleep(delay)
                    continue
                else:
                    logger.error(f"ASR service connection error: {str(e)}")
                    if isinstance(e, httpx.TimeoutException):
                        raise Exception("ASR service request timed out")
                    else:
                        raise Exception(f"ASR service connection error: {str(e)}")
            except Exception as e:
                logger.error(f"ASR service unexpected error: {e}")
                raise Exception(f"ASR service error: {str(e)}")

    async def close(self):
        await self.client.aclose()
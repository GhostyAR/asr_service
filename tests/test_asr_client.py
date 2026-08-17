import pytest
from unittest.mock import AsyncMock, MagicMock, patch, mock_open
from app.services.asr_client import ASRClient


@pytest.mark.asyncio
async def test_asr_client_transcribe_success():
    # Mock the audio file content
    mock_audio_content = b"dummy audio data"

    # Mock the response from the ASR service
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"text": "transcribed text"}

    # Patch the open built-in to return a mock that yields the audio content
    with patch("builtins.open", mock_open(read_data=mock_audio_content)) as mocked_open:
        # Create an instance of ASRClient
        client = ASRClient(timeout=5.0)

        # Replace the internal httpx client's post method with an AsyncMock
        client.client.post = AsyncMock(return_value=mock_response)

        # Call the transcribe method
        result = await client.transcribe("/fake/path/to/audio.mp3")

        # Assertions
        mocked_open.assert_called_once_with("/fake/path/to/audio.mp3", "rb")
        client.client.post.assert_awaited_once()
        args, kwargs = client.client.post.call_args
        # Check that the post was called with the correct URL
        assert args[0].startswith("http://asr-service:8000/transcribe")
        # Check that the files parameter was passed correctly
        assert "files" in kwargs
        # The file passed should be a file-like object (we can check it has a read method)
        assert "file" in kwargs["files"]
        # We can also check that the file object's read method returns the expected data
        # But since we are using mock_open, the file object's read method will return the mock_audio_content
        # when called. However, because we mocked the post method, the read is not called.
        # We can instead check that the post method was called with a file object that is not None.
        assert kwargs["files"]["file"] is not None
        # Check the result
        assert result == "transcribed text"

        # Clean up
        await client.close()
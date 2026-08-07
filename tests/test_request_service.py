import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import BackgroundTasks
from app.services.request_service import submit_transcription_request
import uuid


@pytest.mark.asyncio
async def test_submit_transcription_request():
    # Fixed IDs for reproducibility
    fixed_user_id = uuid.uuid4()
    fixed_audio_file_id = uuid.uuid4()
    fixed_request_id = uuid.uuid4()

    # Mock session
    session = AsyncMock()

    # Mock audio file
    fake_audio_file = MagicMock()
    fake_audio_file.id = fixed_audio_file_id
    fake_audio_file.stored_filename = "stored_filename.mp3"
    fake_audio_file.file_path = f"{fixed_user_id}/stored_filename.mp3"
    fake_audio_file.mime_type = "audio/mpeg"
    fake_audio_file.file_size = 1024
    fake_audio_file.sha256_checksum = "abc123"

    # Mock transcription request
    fake_transcription_request = MagicMock()
    fake_transcription_request.id = fixed_request_id

    # Mock the repository classes
    with patch("app.services.request_service.AudioFileRepository") as mock_audio_file_repo_class, \
         patch("app.services.request_service.TranscriptionRequestRepository") as mock_request_repo_class:

        # Setup the mock instances returned by the class constructors
        mock_audio_file_repo = AsyncMock()
        mock_audio_file_repo.get_by_id_and_user.return_value = fake_audio_file
        mock_audio_file_repo_class.return_value = mock_audio_file_repo

        mock_request_repo = AsyncMock()
        mock_request_repo.create.return_value = fake_transcription_request
        mock_request_repo_class.return_value = mock_request_repo

        # Mock background tasks
        background_tasks = MagicMock(spec=BackgroundTasks)

        # Call the function
        result = await submit_transcription_request(
            background_tasks=background_tasks,
            session=session,
            user_id=str(fixed_user_id),
            audio_file_id=str(fixed_audio_file_id),
        )

        # Assert the result
        assert result == str(fixed_request_id)

        # Assert that the repositories were instantiated with the session
        mock_audio_file_repo_class.assert_called_once_with(session)
        mock_request_repo_class.assert_called_once_with(session)

        # Assert that the audio file repository was called with the correct parameters
        mock_audio_file_repo.get_by_id_and_user.assert_called_once_with(
            str(fixed_audio_file_id),
            str(fixed_user_id)
        )

        # Assert that the transcription request repository create method was called with the correct parameters
        mock_request_repo.create.assert_called_once()
        # Check the keyword arguments passed to create
        args, kwargs = mock_request_repo.create.call_args
        # We expect the following keyword arguments (excluding self):
        # obj_in, user_id, audio_file_id, stored_filename, file_path, mime_type, file_size, sha256_checksum
        assert "obj_in" in kwargs
        assert kwargs["user_id"] == str(fixed_user_id)
        assert kwargs["audio_file_id"] == str(fixed_audio_file_id)
        assert kwargs["stored_filename"] == "stored_filename.mp3"
        assert kwargs["file_path"] == f"{fixed_user_id}/stored_filename.mp3"
        assert kwargs["mime_type"] == "audio/mpeg"
        assert kwargs["file_size"] == 1024
        assert kwargs["sha256_checksum"] == "abc123"

        # Assert that background task was added
        background_tasks.add_task.assert_called_once()
        # Check the background task function and its keyword arguments
        args, kwargs = background_tasks.add_task.call_args
        # The first argument is the function
        assert args[0].__name__ == "_process_transcription_request"
        assert kwargs["request_id"] == str(fixed_request_id)  # request_id
        assert kwargs["user_id"] == str(fixed_user_id)     # user_id
        assert kwargs["audio_file_id"] == str(fixed_audio_file_id)  # audio_file_id
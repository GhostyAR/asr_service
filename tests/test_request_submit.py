import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.models.transcription_request import TranscriptionRequest
from app.db.models.audio_file import AudioFile
from app.db.models.user import User
from uuid import uuid4


@pytest.mark.asyncio
async def test_submit_transcription_request_endpoint(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test submitting a transcription request."""
    # Login to get token
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Submit transcription request
    response = await client.post(
        "/api/v1/requests/",
        json={"audio_file_id": str(test_audio_file.id)},
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 201
    data = response.json()
    assert "id" in data
    assert data["audio_file_id"] == str(test_audio_file.id)
    assert data["user_id"] == str(test_user.id)
    assert data["status"] == "pending"

    # Verify in database
    repo = TranscriptionRequestRepository(db)
    request = await repo.get(data["id"])
    assert request is not None
    assert request.audio_file_id == test_audio_file.id
    assert request.user_id == test_user.id
    # Status is no longer "pending" because the background task has
    # already run with this request's DI session (F8).
    assert request.status != "pending"
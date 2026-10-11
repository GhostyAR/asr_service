import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.models.transcription_request import TranscriptionRequest
from app.db.models.audio_file import AudioFile
from app.db.models.user import User
from app.schemas.transcription_request import TranscriptionRequestCreate
from uuid import uuid4


@pytest.mark.asyncio
async def test_get_transcription_request(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test getting a transcription request by ID."""
    # Login to get token
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Create a transcription request directly in DB for testing
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    # Get the request via API
    response = await client.get(
        f"/api/v1/requests/{request.id}",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == str(request.id)
    assert data["audio_file_id"] == str(test_audio_file.id)
    assert data["user_id"] == str(test_user.id)
    assert data["status"] == request.status


@pytest.mark.asyncio
async def test_get_transcription_request_not_found(client: AsyncClient, db: AsyncSession, test_user: User):
    """Test getting a non-existent transcription request."""
    # Login to get token
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Try to get a non-existent request
    response = await client.get(
        "/api/v1/requests/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 404
    assert "Transcription request not found or access denied" in response.json()["detail"]

@pytest.mark.asyncio
async def test_request_stored_filename_exposes_original_name(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """stored_filename on a request resolves to the audio file's original name.

    Under object storage the blob's stored_filename is the content-addressed
    key (<sha256>.<ext>); the request schema must surface the user-facing
    filename instead.
    """
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    response = await client.get(
        f"/api/v1/requests/{request.id}",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["stored_filename"] == test_audio_file.filename
    assert data["stored_filename"] != test_audio_file.blob.stored_filename

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.models.transcription_request import TranscriptionRequest
from app.db.models.audio_file import AudioFile
from app.db.models.user import User
from app.schemas.user import UserCreate
from app.core.security import get_password_hash
from uuid import uuid4


@pytest.mark.asyncio
async def test_submit_transcription_request_unauthorized(client: AsyncClient, test_audio_file: AudioFile):
    """Test submitting a transcription request without authentication."""
    # Try to submit request without token
    response = await client.post(
        "/api/v1/requests/",
        json={"audio_file_id": str(test_audio_file.id)}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_submit_transcription_request_wrong_user(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test submitting a transcription request for another user's audio file."""
    # Create a second user
    user2_in = UserCreate(email="user2@example.com", password="testpassword")
    user2_hashed_password = get_password_hash(user2_in.password)
    from app.db.repositories.user_repo import UserRepository
    user2_repo = UserRepository(db)
    user2 = await user2_repo.create(user2_in, user2_hashed_password)

    # Login as user2
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": user2.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Try to submit request for test_user's audio file (should fail)
    response = await client.post(
        "/api/v1/requests/",
        json={"audio_file_id": str(test_audio_file.id)},
        headers={"Authorization": f"Bearer {token}"}
    )

    # Should fail because the audio file belongs to test_user, not user2
    assert response.status_code == 404
    assert "Audio file not found or access denied" in response.json()["detail"]


@pytest.mark.asyncio
async def test_get_transcription_request_wrong_user(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test getting another user's transcription request."""
    # Create a second user
    user2_in = UserCreate(email="user2@example.com", password="testpassword")
    user2_hashed_password = get_password_hash(user2_in.password)
    from app.db.repositories.user_repo import UserRepository
    user2_repo = UserRepository(db)
    user2 = await user2_repo.create(user2_in, user2_hashed_password)

    # Login as user2
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": user2.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Create a transcription request for test_user
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=None,
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename=test_audio_file.stored_filename,
        file_path=test_audio_file.file_path,
        mime_type=test_audio_file.mime_type,
        file_size=test_audio_file.file_size,
        sha256_checksum=test_audio_file.sha256_checksum,
    )

    # Try to get the request as user2
    response = await client.get(
        f"/api/v1/requests/{request.id}",
        headers={"Authorization": f"Bearer {token}"}
    )

    # Should fail because the request belongs to test_user, not user2
    assert response.status_code == 404
    assert "Transcription request not found or access denied" in response.json()["detail"]
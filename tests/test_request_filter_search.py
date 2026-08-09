"""
Tests for request filtering, search, and pagination endpoints.
"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import uuid4

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.models.user import User
from app.db.models.audio_file import AudioFile
from app.db.models.transcription_request import TranscriptionRequest
from app.schemas.transcription_request import TranscriptionRequestCreate
from app.schemas.audio_file import AudioFileCreate


@pytest.mark.asyncio
async def test_request_list_with_pagination(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test pagination on the requests list endpoint."""
    # Create multiple transcription requests with unique checksums
    repo = TranscriptionRequestRepository(db)
    for i in range(5):
        await repo.create(
            obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
            user_id=str(test_user.id),
            audio_file_id=str(test_audio_file.id),
            stored_filename=f"unique_file_{i}.mp3",
        )

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Request page size 2, page 1
    response = await client.get(
        "/api/v1/requests/?size=2&page=1",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["size"] == 2
    assert data["page"] == 1
    assert len(data["items"]) == 2
    assert data["total"] == 5
    assert data["pages"] == 3


@pytest.mark.asyncio
async def test_request_list_with_search(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test search filter on the requests list endpoint."""
    # Create transcription requests with different result texts
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="alpha.mp3",
    )
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="beta.wav",
    )
    # Add results
    req1 = await repo.get_by_audio_file(str(test_audio_file.id))
    # Update one with a result containing "hello"
    await repo.update_result(req1[0].id, "Hello world transcription", str(test_user.id))

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Search for "hello"
    response = await client.get(
        "/api/v1/requests/?search=hello",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1
    assert "Hello" in data["items"][0]["result_text"]


@pytest.mark.asyncio
async def test_request_list_with_status_filter(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test status filter on the requests list endpoint."""
    repo = TranscriptionRequestRepository(db)
    # Create requests with different statuses
    req1 = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="status_test_1.mp3",
    )
    req2 = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="status_test_2.mp3",
    )
    # Set statuses
    await repo.update_status(req1.id, "failed", str(test_user.id))
    await repo.update_status(req2.id, "completed", str(test_user.id))

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Filter by failed status
    response = await client.get(
        "/api/v1/requests/?status=failed",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["status"] == "failed"


@pytest.mark.asyncio
async def test_request_list_with_audio_file_filter(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test audio_file_id filter on the requests list endpoint."""
    repo = TranscriptionRequestRepository(db)
    # Create a second audio file
    audio_repo = AudioFileRepository(db)
    file2 = await audio_repo.create(
        obj_in=AudioFileCreate(filename="another.wav"),
        user_id=str(test_user.id),
        stored_filename="file2.wav",
        file_path=f"{test_user.id}/file2.wav",
        mime_type="audio/wav",
        file_size=2048,
        sha256_checksum="checksum2"
    )
    # Create requests for both files
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename=test_audio_file.stored_filename,
    )
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=file2.id),
        user_id=str(test_user.id),
        audio_file_id=str(file2.id),
        stored_filename=file2.stored_filename,
    )

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Filter by the first audio file
    response = await client.get(
        f"/api/v1/requests/?audio_file_id={str(test_audio_file.id)}",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1
    assert str(data["items"][0]["audio_file_id"]) == str(test_audio_file.id)


@pytest.mark.asyncio
async def test_request_list_auth_required(client: AsyncClient):
    """Test that requests list requires authentication."""
    response = await client.get("/api/v1/requests/")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_request_retry(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test retrying a failed transcription request."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename="retry_test.mp3",
    )
    # Set status to failed
    await repo.update_status(req.id, "failed", str(test_user.id))

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Retry the request
    response = await client.post(
        f"/api/v1/requests/{str(req.id)}/retry",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 201
    data = response.json()
    assert "id" in data
    assert data["status"] == "pending"
    assert str(data["audio_file_id"]) == str(test_audio_file.id)


@pytest.mark.asyncio
async def test_request_retry_invalid_status(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test that retrying a pending request returns 400."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
        stored_filename=test_audio_file.stored_filename,
    )

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Attempt to retry the pending request
    response = await client.post(
        f"/api/v1/requests/{str(req.id)}/retry",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 400
    assert "Cannot retry" in response.json()["detail"]


@pytest.mark.asyncio
async def test_request_retry_not_found(client: AsyncClient, db: AsyncSession, test_user: User):
    """Test retrying a non-existent request returns 404."""
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    fake_id = str(uuid4())
    response = await client.post(
        f"/api/v1/requests/{fake_id}/retry",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 404

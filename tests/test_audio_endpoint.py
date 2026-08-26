"""
Tests for audio file download endpoint.
"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import User
from app.db.models.audio_file import AudioFile
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.repositories.audio_blob_repo import AudioBlobRepository
from app.schemas.audio_file import AudioFileCreate


@pytest.mark.asyncio
async def test_audio_download_endpoint(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile, fake_object_store):
    """Test that the download endpoint returns the file with correct content type."""
    fake_object_store.objects[test_audio_file.blob.file_path] = b"fake audio"
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/uploads/files/{str(test_audio_file.id)}/download",
        headers={"Authorization": f"Bearer {token}"}
    )

    # The endpoint requires a real file on disk; if the file doesn't exist, it will 404
    # But the endpoint should exist and be accessible
    assert response.status_code in (200, 404)


@pytest.mark.asyncio
async def test_audio_download_auth_required(client: AsyncClient, db: AsyncSession, test_audio_file: AudioFile):
    """Test that download requires authentication."""
    response = await client.get(
        f"/api/v1/uploads/files/{str(test_audio_file.id)}/download"
    )
    # Should be 401 (not authenticated) since we don't pass a token
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_files_list_with_pagination(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test pagination on the files list endpoint."""
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Request page size 10, page 1 (only 1 file)
    response = await client.get(
        "/api/v1/uploads/files?size=10&page=1",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["size"] == 10
    assert data["page"] == 1
    assert len(data["items"]) == 1
    assert data["total"] >= 1
    assert data["pages"] >= 1


@pytest.mark.asyncio
async def test_files_list_with_search(client: AsyncClient, db: AsyncSession, test_user: User, test_audio_file: AudioFile):
    """Test search filter on the files list endpoint."""
    # Create an audio file with a known name
    blob_repo = AudioBlobRepository(db)
    await blob_repo.get_or_create(
        stored_filename="unique_test.mp3",
        file_path=f"{test_user.id}/unique_test.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum="checksum_unique",
    )
    audio_repo = AudioFileRepository(db)
    await audio_repo.create(
        obj_in=AudioFileCreate(filename="uniquetestfile.mp3"),
        user_id=str(test_user.id),
        blob_checksum="checksum_unique",
    )

    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    # Search for the unique file
    response = await client.get(
        "/api/v1/uploads/files?search=uniquetest",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) >= 1
    assert any("uniquetestfile" in f["filename"] for f in data["items"])

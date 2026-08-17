"""
Integration tests for the transcription request TXT download endpoint.
"""
import pytest
from httpx import AsyncClient
from uuid import uuid4

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


@pytest.mark.asyncio
async def test_download_transcription_completed(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Download a completed transcription request as TXT."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_result(req.id, "Hello world transcription", str(test_user.id))

    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    assert response.text == "Hello world transcription"
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert "attachment" in response.headers["content-disposition"]


@pytest.mark.asyncio
async def test_download_transcription_not_completed(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Downloading a non-completed request returns 400."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_download_transcription_not_found(
    client: AsyncClient, test_user
):
    """Downloading a non-existent request returns 404."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    fake_id = str(uuid4())
    response = await client.get(
        f"/api/v1/requests/{fake_id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_download_transcription_auth_required(client: AsyncClient):
    """Download endpoint requires authentication."""
    response = await client.get(f"/api/v1/requests/{uuid4()}/download")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_download_transcription_filename_in_content_disposition(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Verify Content-Disposition filename uses the request ID prefix."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_result(req.id, "Hello world transcription", str(test_user.id))

    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200
    content_disp = response.headers["content-disposition"]
    # Filename should contain the request ID prefix
    request_id_prefix = str(req.id)[:8]
    assert request_id_prefix in content_disp
    assert "transcription-" in content_disp
    assert ".txt" in content_disp


@pytest.mark.asyncio
async def test_download_transcription_ownership_check(
    client: AsyncClient, db, test_user, test_user2, test_audio_file
):
    """Verify a user cannot download another user's transcription."""
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_result(req.id, "Secret transcription", str(test_user.id))

    # Login as the second user
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user2.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]

    response = await client.get(
        f"/api/v1/requests/{req.id}/download",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 404

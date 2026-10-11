"""
Integration tests for the lightweight polling endpoint (ETag + 304).
"""
import pytest
from httpx import AsyncClient

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


async def _login(client: AsyncClient, user) -> dict:
    """Authenticate a fixture user and return the Authorization header."""
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": user.email, "password": "testpassword"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.asyncio
async def test_statuses_returns_id_and_status_only(
    client: AsyncClient, db, test_user, test_audio_file
):
    """The payload carries only id and status — no filenames, results or errors."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload == [{"id": str(request.id), "status": "pending"}]
    assert set(payload[0].keys()) == {"id", "status"}


@pytest.mark.asyncio
async def test_statuses_sets_etag_and_no_store(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Both the ETag and Cache-Control: no-store headers are present."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    assert response.headers.get("etag")
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_statuses_returns_304_when_unchanged(
    client: AsyncClient, db, test_user, test_audio_file
):
    """Re-requesting with an If-None-Match from an unchanged view yields an empty 304."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    first = await client.get("/api/v1/requests/statuses", headers=headers)
    etag = first.headers["etag"]

    second = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": etag},
    )

    assert second.status_code == 304
    assert second.content == b""
    assert second.headers.get("etag") == etag
    assert second.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_statuses_etag_changes_when_status_transitions(
    client: AsyncClient, db, test_user, test_audio_file
):
    """After a status transition the stale ETag no longer matches, so a 200 returns."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user)

    first = await client.get("/api/v1/requests/statuses", headers=headers)
    stale_etag = first.headers["etag"]

    await repo.update_status(str(request.id), "completed", str(test_user.id))

    after = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": stale_etag},
    )

    assert after.status_code == 200
    assert after.json() == [{"id": str(request.id), "status": "completed"}]
    assert after.headers["etag"] != stale_etag


@pytest.mark.asyncio
async def test_statuses_etag_changes_when_row_appears(
    client: AsyncClient, db, test_user, test_audio_file
):
    """A newly created request invalidates the previous ETag."""
    repo = TranscriptionRequestRepository(db)
    headers = await _login(client, test_user)

    empty = await client.get("/api/v1/requests/statuses", headers=headers)
    empty_etag = empty.headers["etag"]
    assert empty.json() == []

    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    after = await client.get(
        "/api/v1/requests/statuses",
        headers={**headers, "If-None-Match": empty_etag},
    )

    assert after.status_code == 200
    assert len(after.json()) == 1


@pytest.mark.asyncio
async def test_statuses_requires_authentication(client: AsyncClient):
    """An unauthenticated call is rejected before any query runs."""
    response = await client.get("/api/v1/requests/statuses")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_statuses_excludes_other_users(
    client: AsyncClient, db, test_user, test_user2, test_audio_file
):
    """A user only ever sees their own rows in the status payload."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    headers = await _login(client, test_user2)

    response = await client.get("/api/v1/requests/statuses", headers=headers)

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_statuses_rejects_invalid_status_filter(
    client: AsyncClient, test_user
):
    """An unknown status value is a 400, matching GET /requests/ behaviour."""
    headers = await _login(client, test_user)

    response = await client.get(
        "/api/v1/requests/statuses", params={"status": "bogus"}, headers=headers
    )

    assert response.status_code == 400
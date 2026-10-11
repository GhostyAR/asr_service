"""Integration tests for the Redis rate limiter (M3).

Uses the real compose Redis: the autouse fixture initializes the shared
client and flushes counters before each test, then fully resets the module
state at teardown — other test files rely on the limiter failing open with
Redis uninitialized, so an initialized client must never leak.
"""
import io
import time

import pytest
import pytest_asyncio

import app.core.redis as redis_module
from app.core.security import create_access_token
from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


@pytest_asyncio.fixture(autouse=True)
async def live_redis():
    """Real Redis for this module only; no leakage into other test files."""
    redis_module._client = None
    redis_module._breaker = None
    await redis_module.init_redis()
    await redis_module.get_redis().flushdb()
    yield
    await redis_module.close_redis()


def auth_headers(user) -> dict:
    return {
        "Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"
    }


@pytest.mark.asyncio
async def test_sixth_login_within_window_gets_429(client):
    for _ in range(5):
        resp = await client.post(
            "/api/v1/auth/login",
            data={"username": "nobody@example.com", "password": "wrong"},
        )
        assert resp.status_code == 400  # limiter passed the request through

    sixth = await client.post(
        "/api/v1/auth/login",
        data={"username": "nobody@example.com", "password": "wrong"},
    )

    assert sixth.status_code == 429
    assert sixth.json() == {"detail": "Rate limit exceeded"}
    assert sixth.headers["x-ratelimit-limit"] == "5"
    assert sixth.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(sixth.headers["retry-after"]) <= 60
    assert time.time() < int(sixth.headers["x-ratelimit-reset"]) <= time.time() + 61


@pytest.mark.asyncio
async def test_read_tier_headers_on_auth_me(client, test_user):
    resp = await client.get("/api/v1/auth/me", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert resp.headers["x-ratelimit-remaining"] == "119"
    assert time.time() < int(resp.headers["x-ratelimit-reset"]) <= time.time() + 61


@pytest.mark.asyncio
async def test_read_tier_headers_on_requests_list(client, test_user):
    resp = await client.get("/api/v1/requests/", headers=auth_headers(test_user))
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_read_tier_headers_on_request_get(client, db, test_user, test_audio_file):
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    resp = await client.get(
        f"/api/v1/requests/{req.id}", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_heavy_tier_headers_on_upload(client, test_user, fake_object_store):
    file = io.BytesIO(
        b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    )
    resp = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", file, "audio/mpeg")},
    )
    assert resp.status_code == 201
    assert resp.headers["x-ratelimit-limit"] == "10"
    assert resp.headers["x-ratelimit-remaining"] == "9"


@pytest.mark.asyncio
async def test_heavy_tier_trips_at_11th_upload(client, test_user, fake_object_store):
    file_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    for _ in range(10):
        resp = await client.post(
            "/api/v1/uploads/upload",
            headers=auth_headers(test_user),
            files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
        )
        assert resp.status_code == 201  # limiter passed the request through

    eleventh = await client.post(
        "/api/v1/uploads/upload",
        headers=auth_headers(test_user),
        files={"file": ("test.mp3", io.BytesIO(file_bytes), "audio/mpeg")},
    )

    assert eleventh.status_code == 429
    assert eleventh.json() == {"detail": "Rate limit exceeded"}
    assert eleventh.headers["x-ratelimit-limit"] == "10"
    assert eleventh.headers["x-ratelimit-remaining"] == "0"
    assert 1 <= int(eleventh.headers["retry-after"]) <= 60


@pytest.mark.asyncio
async def test_openapi_documents_429_on_limited_routes(client):
    schema = (await client.get("/openapi.json")).json()
    login_op = schema["paths"]["/api/v1/auth/login"]["post"]
    assert "429" in login_op["responses"]
    me_op = schema["paths"]["/api/v1/auth/me"]["get"]
    assert "429" in me_op["responses"]


@pytest.mark.asyncio
async def test_statuses_headers_on_200_and_304(client, test_user):
    headers = auth_headers(test_user)
    first = await client.get("/api/v1/requests/statuses", headers=headers)
    assert first.status_code == 200
    assert first.headers["x-ratelimit-limit"] == "120"

    etag = first.headers["etag"]
    second = await client.get(
        "/api/v1/requests/statuses", headers={**headers, "If-None-Match": etag}
    )
    assert second.status_code == 304
    assert second.headers["x-ratelimit-limit"] == "120"


@pytest.mark.asyncio
async def test_audio_download_headers(client, test_user, test_audio_file, fake_object_store):
    fake_object_store.objects[test_audio_file.blob.file_path] = b"fake audio"
    resp = await client.get(
        f"/api/v1/uploads/files/{test_audio_file.id}/download",
        headers=auth_headers(test_user),
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert "attachment" in resp.headers["content-disposition"]


@pytest.mark.asyncio
async def test_transcription_download_headers(client, db, test_user, test_audio_file):
    repo = TranscriptionRequestRepository(db)
    req = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_result(req.id, "Hello world transcription", str(test_user.id))

    resp = await client.get(
        f"/api/v1/requests/{req.id}/download", headers=auth_headers(test_user)
    )
    assert resp.status_code == 200
    assert resp.headers["x-ratelimit-limit"] == "120"
    assert "attachment" in resp.headers["content-disposition"]

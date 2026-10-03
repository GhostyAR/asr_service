"""
Unit tests for the status-only repository method used by the polling endpoint.
"""
import pytest

from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
from app.schemas.transcription_request import TranscriptionRequestCreate


@pytest.mark.asyncio
async def test_get_statuses_returns_id_and_status_pairs(db, test_user, test_audio_file):
    """Returns (id, status) string tuples for the user's requests."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    rows = await repo.get_statuses_by_user(str(test_user.id))

    assert len(rows) == 1
    row_id, row_status = rows[0]
    assert str(request.id) == row_id
    assert row_status == "pending"


@pytest.mark.asyncio
async def test_get_statuses_reflects_status_transition(db, test_user, test_audio_file):
    """Status in the returned pair tracks the persisted column after an update."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    await repo.update_status(str(request.id), "processing", str(test_user.id))

    rows = await repo.get_statuses_by_user(str(test_user.id))
    assert rows[0][1] == "processing"


@pytest.mark.asyncio
async def test_get_statuses_excludes_other_users(db, test_user, test_user2, test_audio_file):
    """A second user's requests never appear in the first user's status list."""
    repo = TranscriptionRequestRepository(db)
    await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    rows = await repo.get_statuses_by_user(str(test_user2.id))

    assert rows == []


@pytest.mark.asyncio
async def test_get_statuses_respects_status_filter(db, test_user, test_audio_file):
    """The status filter narrows the result set to matching rows only."""
    repo = TranscriptionRequestRepository(db)
    request = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    await repo.update_status(str(request.id), "completed", str(test_user.id))

    pending_rows = await repo.get_statuses_by_user(str(test_user.id), status="pending")
    completed_rows = await repo.get_statuses_by_user(str(test_user.id), status="completed")

    assert pending_rows == []
    assert len(completed_rows) == 1


@pytest.mark.asyncio
async def test_get_statuses_honours_pagination(db, test_user, test_audio_file):
    """Page 2 returns different rows than page 1 when more than one request exists."""
    repo = TranscriptionRequestRepository(db)
    first = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )
    second = await repo.create(
        obj_in=TranscriptionRequestCreate(audio_file_id=test_audio_file.id),
        user_id=str(test_user.id),
        audio_file_id=str(test_audio_file.id),
    )

    page_one = await repo.get_statuses_by_user(str(test_user.id), page=1, size=1)
    page_two = await repo.get_statuses_by_user(str(test_user.id), page=2, size=1)

    assert len(page_one) == 1
    assert len(page_two) == 1
    assert page_one[0][0] != page_two[0][0]
    assert {page_one[0][0], page_two[0][0]} == {str(first.id), str(second.id)}
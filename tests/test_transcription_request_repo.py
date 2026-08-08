"""
Unit tests for TranscriptionRequestRepository using PostgreSQL test database.
"""
import os
import sys
import uuid
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Test database URL - use PostgreSQL for testing to match production
# Can be overridden by TEST_DATABASE_URL environment variable
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"
)

@pytest.fixture
async def async_engine():
    """Create an async engine for testing (function-scoped)."""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=False,
        future=True,
    )
    # Create all tables
    async with engine.begin() as conn:
        # Import the base here to ensure models are registered
        from app.db.base import Base
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    # Drop all tables after each test
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.fixture
async def async_session(async_engine):
    async with async_engine.connect() as conn:
        trans = await conn.begin()
        async_session_maker = sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False
        )
        async with async_session_maker() as session:
            yield session
        await trans.commit()

def test_transcription_request_model_creation():
    from app.db.models.transcription_request import TranscriptionRequest
    import uuid

    # Test basic instantiation
    request = TranscriptionRequest(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        audio_file_id=uuid.uuid4(),
        status="pending"
    )

    assert request.user_id is not None
    assert request.audio_file_id is not None
    assert request.status == "pending"
    # created_at and updated_at are set by the database on insert, so they may be None in a transient instance


def test_transcription_request_schemas():
    from app.schemas.transcription_request import TranscriptionRequestCreate, TranscriptionRequestRead
    import uuid
    from datetime import datetime

    # Test Create schema
    create_data = TranscriptionRequestCreate(audio_file_id=uuid.uuid4())
    assert create_data.audio_file_id is not None

    # Test Read schema
    read_data = TranscriptionRequestRead(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        audio_file_id=uuid.uuid4(),
        status="pending",
        created_at=datetime.now(),
        updated_at=datetime.now()
    )
    assert read_data.id is not None
    assert read_data.status == "pending"


@pytest.mark.anyio
async def test_transcription_request_repo_create():
    from unittest.mock import AsyncMock
    from app.db.repositories.transcription_request_repo import TranscriptionRequestRepository
    from app.schemas.transcription_request import TranscriptionRequestCreate
    from app.db.models.transcription_request import TranscriptionRequest
    import uuid

    # Create a mock async session
    mock_session = AsyncMock()
    # We also need to mock the execute method for the get methods if we test them, but for create we don't need it.

    repo = TranscriptionRequestRepository(mock_session)
    user_id_val = uuid.uuid4()
    audio_file_id_val = uuid.uuid4()
    create_data = TranscriptionRequestCreate(audio_file_id=audio_file_id_val)

    request = await repo.create(
        obj_in=create_data,
        user_id=user_id_val,
        audio_file_id=audio_file_id_val,
        stored_filename="test.mp3",
        file_path="user_id/test.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum="abc123"
    )

    # Check that the add method was called with a TranscriptionRequest instance
    mock_session.add.assert_called_once()
    args, kwargs = mock_session.add.call_args
    added_object = args[0]
    assert isinstance(added_object, TranscriptionRequest)
    assert added_object.user_id == user_id_val
    assert added_object.audio_file_id == audio_file_id_val
    assert added_object.stored_filename == "test.mp3"
    assert added_object.file_path == "user_id/test.mp3"
    assert added_object.mime_type == "audio/mpeg"
    assert added_object.file_size == 1024
    assert added_object.sha256_checksum == "abc123"

    # Check that commit and refresh were called
    mock_session.commit.assert_awaited_once()
    mock_session.refresh.assert_awaited_once()

    # The returned object should be the same as the one added
    assert request is added_object
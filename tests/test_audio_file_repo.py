"""
Unit tests fclearor AudioFileRepository using PostgreSQL test database.
"""
import os
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.db.models.audio_file import AudioFile
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.schemas.audio_file import AudioFileCreate

# Test database URL - use PostgreSQL for testing to match production
# Can be overridden by TEST_DATABASE_URL environment variable
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"
)

@pytest.fixture(scope="session")
async def async_engine():
    """Create an async engine for testing (session-scoped)."""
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
    # Drop all tables at the end of test session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.fixture
async def async_session(async_engine):
    """Create an async session for testing (function-scoped)."""
    # Begin a transaction
    async with async_engine.begin() as conn:
        # Start a transaction
        trans = await conn.begin()

        # Configure session to use this transaction
        async_session_maker = sessionmaker(
            bind=async_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        async with async_session_maker() as session:
            # Bind the session to the connection and transaction
            # This allows us to rollback after each test
            yield session

        # Rollback the transaction to clean up
        await trans.rollback()

@pytest.mark.asyncio
async def test_create_audio_file(async_session):
    """Test creating a new audio file."""
    repo = AudioFileRepository(async_session)
    audio_file_in = AudioFileCreate(filename="test.mp3")

    audio_file = await repo.create(
        obj_in=audio_file_in,
        user_id="123e4567-e89b-12d3-a456-426614174000",
        stored_filename="a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        file_path="123e4567-e89b-12d3-a456-426614174000/a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )

    assert audio_file.id is not None
    assert audio_file.user_id == "123e4567-e89b-12d3-a456-426614174000"
    assert audio_file.filename == "test.mp3"
    assert audio_file.stored_filename == "a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3"
    assert audio_file.file_path == "123e4567-e89b-12d3-a456-426614174000/a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3"
    assert audio_file.mime_type == "audio/mpeg"
    assert audio_file.file_size == 1024
    assert audio_file.sha256_checksum == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

@pytest.mark.asyncio
async def test_get_by_user(async_session):
    """Test getting audio files by user ID."""
    repo = AudioFileRepository(async_session)
    user_id = "123e4567-e89b-12d3-a456-426614174000"
    other_user_id = "123e4567-e89b-12d3-a456-426614174001"

    # Create audio files for the user
    audio_file_in = AudioFileCreate(filename="test1.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        stored_filename="stored1.mp3",
        file_path=f"{user_id}/stored1.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum="sha1"
    )
    audio_file_in = AudioFileCreate(filename="test2.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        stored_filename="stored2.mp3",
        file_path=f"{user_id}/stored2.mp3",
        mime_type="audio/mpeg",
        file_size=2048,
        sha256_checksum="sha2"
    )
    # Create an audio file for another user
    audio_file_in = AudioFileCreate(filename="other.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=other_user_id,
        stored_filename="other.mp3",
        file_path=f"{other_user_id}/other.mp3",
        mime_type="audio/mpeg",
        file_size=512,
        sha256_checksum="sha_other"
    )

    # Retrieve files for the user
    files = await repo.get_by_user(user_id)
    assert len(files) == 2
    filenames = {f.filename for f in files}
    assert filenames == {"test1.mp3", "test2.mp3"}

@pytest.mark.asyncio
async def test_get_by_id(async_session):
    """Test getting an audio file by ID and user ID."""
    repo = AudioFileRepository(async_session)
    user_id = "123e4567-e89b-12d3-a456-426614174000"

    # Create an audio file
    audio_file_in = AudioFileCreate(filename="test.mp3")
    created_file = await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        stored_filename="stored.mp3",
        file_path=f"{user_id}/stored.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum="sha123"
    )

    # Retrieve the file by ID and user ID
    file = await repo.get_by_id(str(created_file.id), user_id)
    assert file is not None
    assert file.id == created_file.id
    assert file.filename == "test.mp3"

    # Retrieve with wrong user ID should return None
    file = await repo.get_by_id(str(created_file.id), "wrong-user-id")
    assert file is None

@pytest.mark.asyncio
async def test_get_by_id_not_found(async_session):
    """Test getting a non-existent audio file by ID returns None."""
    repo = AudioFileRepository(async_session)
    user_id = "123e4567-e89b-12d3-a456-426614174000"

    file = await repo.get_by_id("non-existent-id", user_id)
    assert file is None

@pytest.mark.asyncio
async def test_delete(async_session):
    """Test deleting an audio file."""
    repo = AudioFileRepository(async_session)
    user_id = "123e4567-e89b-12d3-a456-426614174000"

    # Create an audio file
    audio_file_in = AudioFileCreate(filename="todelete.mp3")
    created_file = await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        stored_filename="todelete.mp3",
        file_path=f"{user_id}/todelete.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum="tosha"
    )

    # Delete the file
    result = await repo.delete(str(created_file.id), user_id)
    assert result is True

    # Verify it's deleted
    file = await repo.get_by_id(str(created_file.id), user_id)
    assert file is None

    # Deleting again should return False
    result = await repo.delete(str(created_file.id), user_id)
    assert result is False

@pytest.mark.asyncio
async def test_get_by_checksum(async_session):
    """Test getting an audio file by checksum and user ID."""
    repo = AudioFileRepository(async_session)
    user_id = "123e4567-e89b-12d3-a456-426614174000"
    checksum = "aaabbbcccdddeeefff"

    # Create an audio file
    audio_file_in = AudioFileCreate(filename="checksumtest.mp3")
    created_file = await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        stored_filename="checksumtest.mp3",
        file_path=f"{user_id}/checksumtest.mp3",
        mime_type="audio/mpeg",
        file_size=1024,
        sha256_checksum=checksum
    )

    # Retrieve by checksum
    file = await repo.get_by_checksum(user_id, checksum)
    assert file is not None
    assert file.id == created_file.id

    # Retrieve with wrong checksum should return None
    file = await repo.get_by_checksum(user_id, "wrongchecksum")
    assert file is None
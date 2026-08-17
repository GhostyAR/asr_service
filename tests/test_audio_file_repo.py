"""
Unit tests for AudioFileRepository using PostgreSQL test database.
"""
import os
import sys
import uuid
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

import pytest_asyncio

from app.db.models.user import User
from app.db.models.audio_file import AudioFile
from app.db.repositories.audio_file_repo import AudioFileRepository
from app.db.repositories.audio_blob_repo import AudioBlobRepository
from app.db.repositories.user_repo import UserRepository
from app.schemas.audio_file import AudioFileCreate
from app.schemas.user import UserCreate
from app.core.security import get_password_hash

# Test database URL - use PostgreSQL for testing to match production
# Can be overridden by TEST_DATABASE_URL environment variable
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"
)

@pytest_asyncio.fixture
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

@pytest_asyncio.fixture
async def async_session(async_engine):
    async with async_engine.connect() as conn:
        trans = await conn.begin()
        async_session_maker = sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False
        )
        async with async_session_maker() as session:
            yield session
        await trans.commit()

@pytest.mark.asyncio
async def test_create_audio_file(async_session):
    """Test creating a new audio file."""
    # Create a user first
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="test@example.com", password="testpassword")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    # Create the blob first (content-addressable)
    blob_repo = AudioBlobRepository(async_session)
    checksum = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    await blob_repo.get_or_create(
        stored_filename="a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        file_path=f"{user.id}/a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum=checksum,
    )

    repo = AudioFileRepository(async_session)
    audio_file_in = AudioFileCreate(filename="test.mp3")

    audio_file = await repo.create(
        obj_in=audio_file_in,
        user_id=str(user.id),
        blob_checksum=checksum,
    )

    assert audio_file.id is not None
    assert str(audio_file.user_id) == str(user.id)
    assert audio_file.filename == "test.mp3"
    assert audio_file.blob.stored_filename == "a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3"
    assert audio_file.blob.file_path == f"{user.id}/a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3"
    assert audio_file.blob.mime_type == "audio/mpeg"
    assert audio_file.blob.file_size == 1024
    assert audio_file.blob.sha256_checksum == checksum

@pytest.mark.asyncio
async def test_get_by_user(async_session):
    """Test getting audio files by user ID."""
    # Create users
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="user1@example.com", password="password1")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    other_user_in = UserCreate(email="user2@example.com", password="password2")
    other_hashed_password = get_password_hash(other_user_in.password)
    other_user = await user_repo.create(other_user_in, other_hashed_password)

    blob_repo = AudioBlobRepository(async_session)
    repo = AudioFileRepository(async_session)
    user_id = user.id
    other_user_id = other_user.id

    # Create audio files for the user
    await blob_repo.get_or_create(
        stored_filename="stored1.mp3",
        file_path=f"{user_id}/stored1.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum="sha1",
    )
    audio_file_in = AudioFileCreate(filename="test1.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        blob_checksum="sha1",
    )

    await blob_repo.get_or_create(
        stored_filename="stored2.mp3",
        file_path=f"{user_id}/stored2.mp3",
        file_size=2048,
        mime_type="audio/mpeg",
        sha256_checksum="sha2",
    )
    audio_file_in = AudioFileCreate(filename="test2.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=user_id,
        blob_checksum="sha2",
    )

    # Create an audio file for another user
    await blob_repo.get_or_create(
        stored_filename="other.mp3",
        file_path=f"{other_user_id}/other.mp3",
        file_size=512,
        mime_type="audio/mpeg",
        sha256_checksum="sha_other",
    )
    audio_file_in = AudioFileCreate(filename="other.mp3")
    await repo.create(
        obj_in=audio_file_in,
        user_id=other_user_id,
        blob_checksum="sha_other",
    )

    # Retrieve files for the user
    files, total = await repo.get_by_user(user_id, page=1, size=10)
    assert len(files) == 2
    assert total == 2
    filenames = {f.filename for f in files}
    assert filenames == {"test1.mp3", "test2.mp3"}

@pytest.mark.asyncio
async def test_get_by_id(async_session):
    """Test getting an audio file by ID and user ID."""
    # Create a user
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="user@example.com", password="password")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    blob_repo = AudioBlobRepository(async_session)
    repo = AudioFileRepository(async_session)
    user_id = user.id

    # Create the blob first
    await blob_repo.get_or_create(
        stored_filename="stored.mp3",
        file_path=f"{user_id}/stored.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum="sha123",
    )

    # Create an audio file
    audio_file_in = AudioFileCreate(filename="test.mp3")
    created_file = await repo.create(
        obj_in=audio_file_in,
        user_id=str(user_id),
        blob_checksum="sha123",
    )

    # Retrieve the file by ID and user ID
    file = await repo.get_by_id(str(created_file.id), str(user_id))
    assert file is not None
    assert file.id == created_file.id
    assert file.filename == "test.mp3"

    # Retrieve with wrong user ID should return None
    file = await repo.get_by_id(str(created_file.id), str(uuid.uuid4()))
    assert file is None

@pytest.mark.asyncio
async def test_get_by_id_not_found(async_session):
    """Test getting a non-existent audio file by ID returns None."""
    # Create a user
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="user@example.com", password="password")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    repo = AudioFileRepository(async_session)
    user_id = user.id

    # Use a valid UUID string that doesn't exist in the database
    non_existent_id = "00000000-0000-0000-0000-000000000000"
    file = await repo.get_by_id(non_existent_id, str(user_id))
    assert file is None

@pytest.mark.asyncio
async def test_delete(async_session):
    """Test deleting an audio file."""
    # Create a user
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="user@example.com", password="password")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    blob_repo = AudioBlobRepository(async_session)
    repo = AudioFileRepository(async_session)
    user_id = user.id

    # Create the blob first
    await blob_repo.get_or_create(
        stored_filename="todelete.mp3",
        file_path=f"{user_id}/todelete.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum="tosha",
    )

    # Create an audio file
    audio_file_in = AudioFileCreate(filename="todelete.mp3")
    created_file = await repo.create(
        obj_in=audio_file_in,
        user_id=str(user_id),
        blob_checksum="tosha",
    )

    # Delete the file
    result = await repo.delete(str(created_file.id), str(user_id))
    assert result is True

    # Verify it's deleted
    file = await repo.get_by_id(str(created_file.id), str(user_id))
    assert file is None

    # Deleting again should return False
    result = await repo.delete(str(created_file.id), str(user_id))
    assert result is False

@pytest.mark.asyncio
async def test_get_by_checksum_via_blob_repo(async_session):
    """Test getting a blob by checksum (replaces deleted AudioFile.get_by_checksum)."""
    # Create a user first
    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="user@example.com", password="password")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)

    blob_repo = AudioBlobRepository(async_session)
    checksum = "aaabbbcccdddeeefff"

    # Create the blob
    await blob_repo.get_or_create(
        stored_filename="checksumtest.mp3",
        file_path=f"{user.id}/checksumtest.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum=checksum,
    )

    # Retrieve by checksum
    blob = await blob_repo.get(checksum)
    assert blob is not None
    assert blob.sha256_checksum == checksum
    assert blob.stored_filename == "checksumtest.mp3"

    # Retrieve with wrong checksum should return None
    blob = await blob_repo.get("wrongchecksum")
    assert blob is None

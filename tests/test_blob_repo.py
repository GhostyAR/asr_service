"""
Unit tests for AudioBlob model and AudioBlobRepository.
Tests TDD: these should fail (RED) before implementation because
AudioBlob model and AudioBlobRepository don't exist yet.
"""
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, joinedload
from app.db.base import Base
from app.db.models.audio_blob import AudioBlob
from app.db.repositories.audio_blob_repo import AudioBlobRepository

# This test DB URL must match the container's TEST_DATABASE_URL
TEST_DATABASE_URL = "postgresql+asyncpg://asr_user:secure_password@db:5432/asr_db"

@pytest_asyncio.fixture
async def async_engine():
    engine = create_async_engine(TEST_DATABASE_URL, echo=False, future=True)
    async with engine.begin() as conn:
        from app.db.models.audio_blob import AudioBlob  # ensure model registered
        from app.db.models.audio_file import AudioFile  # ensure model registered
        await conn.run_sync(Base.metadata.create_all)
    yield engine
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
        await trans.rollback()

@pytest.mark.asyncio
async def test_get_or_create_inserts_new_blob(async_session):
    """New checksum → new AudioBlob row created."""
    repo = AudioBlobRepository(async_session)
    blob = await repo.get_or_create(
        stored_filename="abc-123.wav",
        file_path="user1/abc-123.wav",
        file_size=1024,
        mime_type="audio/wav",
        sha256_checksum="checksum_abc",
    )
    assert blob.sha256_checksum == "checksum_abc"
    assert blob.stored_filename == "abc-123.wav"
    assert blob.file_size == 1024

@pytest.mark.asyncio
async def test_get_or_create_returns_existing_on_duplicate(async_session):
    """Same checksum → returns existing row, no duplicate, no IntegrityError."""
    repo = AudioBlobRepository(async_session)
    blob1 = await repo.get_or_create(
        stored_filename="abc-123.wav", file_path="user1/abc-123.wav",
        file_size=1024, mime_type="audio/wav", sha256_checksum="checksum_abc",
    )
    blob2 = await repo.get_or_create(
        stored_filename="different_name.wav", file_path="user2/different.wav",
        file_size=512, mime_type="audio/mpeg", sha256_checksum="checksum_abc",
    )
    assert blob1.sha256_checksum == blob2.sha256_checksum
    # sha256_checksum is the PK — two rows with the same PK are the same row
    assert blob2.stored_filename == "abc-123.wav"  # original wins (ON CONFLICT DO NOTHING)

@pytest.mark.asyncio
async def test_get_returns_blob(async_session):
    repo = AudioBlobRepository(async_session)
    await repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_x",
    )
    blob = await repo.get("cs_x")
    assert blob is not None
    assert blob.stored_filename == "f.wav"
    nonexistent = await repo.get("nonexistent")
    assert nonexistent is None

@pytest.mark.asyncio
async def test_get_reference_count_counts_audio_files(async_session):
    """get_reference_count must count rows in audio_files referencing this blob."""
    from app.db.models.audio_file import AudioFile
    from app.db.models.user import User
    user = User(email="refcount@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_ref",
    )
    af1 = AudioFile(user_id=user.id, filename="a.wav", blob_checksum="cs_ref")
    af2 = AudioFile(user_id=user.id, filename="b.wav", blob_checksum="cs_ref")
    async_session.add_all([af1, af2])
    await async_session.commit()
    count = await blob_repo.get_reference_count("cs_ref")
    assert count == 2
    count_zero = await blob_repo.get_reference_count("nonexistent")
    assert count_zero == 0

@pytest.mark.asyncio
async def test_delete_removes_blob(async_session, fake_object_store):
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_del",
    )
    result = await blob_repo.delete("cs_del")
    assert result is True
    assert await blob_repo.get("cs_del") is None
    result2 = await blob_repo.delete("cs_del")
    assert result2 is False

@pytest.mark.asyncio
async def test_audio_file_blob_relationship(async_session):
    """AudioFile.blob relationship should resolve via blob_checksum FK."""
    from app.db.models.audio_file import AudioFile
    from app.db.models.user import User
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="test.wav", file_path="user/test.wav",
        file_size=1024, mime_type="audio/wav", sha256_checksum="cs_rel",
    )
    user = User(email="rel@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    af = AudioFile(user_id=user.id, filename="mytest.wav", blob_checksum="cs_rel")
    async_session.add(af)
    await async_session.commit()
    await async_session.refresh(af)
    # Load with blob joined
    result = await async_session.execute(
        select(AudioFile).options(joinedload(AudioFile.blob)).where(AudioFile.id == af.id)
    )
    af_loaded = result.scalar_one()
    assert af_loaded.blob is not None
    assert af_loaded.blob.stored_filename == "test.wav"

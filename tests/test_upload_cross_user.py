"""
Integration test: verify cross-user blob deduplication.

When two different users upload files with identical content, only one
audio_blob row should exist (content-addressable), but each user gets
their own audio_file row pointing to the shared blob.
"""
import io
import os
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select

from app.main import app
from app.db.session import get_async_db
from app.db.models.audio_file import AudioFile
from app.db.models.audio_blob import AudioBlob
from app.db.repositories.audio_blob_repo import AudioBlobRepository

# Test database URL - use PostgreSQL for testing to match production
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
    async with engine.begin() as conn:
        from app.db.base import Base
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def async_session(async_engine):
    """Create an async session for testing (function-scoped)."""
    async with async_engine.connect() as conn:
        trans = await conn.begin()
        async_session_maker = sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False
        )
        async with async_session_maker() as session:
            yield session
        await trans.commit()


@pytest_asyncio.fixture
async def client(async_session):
    """Create a test client with database override."""
    app.dependency_overrides[get_async_db] = lambda: async_session
    async with AsyncClient(app=app, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_cross_user_blob_dedup(client: AsyncClient, async_session: AsyncSession, fake_object_store):
    """Two users uploading identical content create one blob, two file records."""
    # Register and login user1
    user1_email = "alice@example.com"
    user1_pass = "password123"
    await client.post(
        "/api/v1/auth/register",
        json={"email": user1_email, "password": user1_pass}
    )
    login1 = await client.post(
        "/api/v1/auth/login",
        data={"username": user1_email, "password": user1_pass}
    )
    assert login1.status_code == 200
    token1 = login1.json()["access_token"]
    headers1 = {"Authorization": f"Bearer {token1}"}

    # Register and login user2
    user2_email = "bob@example.com"
    user2_pass = "password123"
    await client.post(
        "/api/v1/auth/register",
        json={"email": user2_email, "password": user2_pass}
    )
    login2 = await client.post(
        "/api/v1/auth/login",
        data={"username": user2_email, "password": user2_pass}
    )
    assert login2.status_code == 200
    token2 = login2.json()["access_token"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    # Both users upload the same content
    identical_content = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"

    file1 = io.BytesIO(identical_content)
    file1.name = "alice_upload.mp3"
    file1.content_type = "audio/mpeg"
    resp1 = await client.post(
        "/api/v1/uploads/upload",
        headers=headers1,
        files={"file": ("alice_upload.mp3", file1, "audio/mpeg")}
    )
    assert resp1.status_code == 201
    file1_data = resp1.json()

    file2 = io.BytesIO(identical_content)
    file2.name = "bob_upload.mp3"
    file2.content_type = "audio/mpeg"
    resp2 = await client.post(
        "/api/v1/uploads/upload",
        headers=headers2,
        files={"file": ("bob_upload.mp3", file2, "audio/mpeg")}
    )
    assert resp2.status_code == 201
    file2_data = resp2.json()

    # Both uploads should share the same checksum
    assert file1_data["sha256_checksum"] == file2_data["sha256_checksum"]

    # Verify only ONE blob row exists for this checksum
    blob_repo = AudioBlobRepository(async_session)
    blob = await blob_repo.get(file1_data["sha256_checksum"])
    assert blob is not None
    assert blob.sha256_checksum == file1_data["sha256_checksum"]

    # Count audio_blob rows for this checksum
    blob_count_result = await async_session.execute(
        select(AudioBlob).where(AudioBlob.sha256_checksum == file1_data["sha256_checksum"])
    )
    blob_rows = blob_count_result.scalars().all()
    assert len(blob_rows) == 1, f"Expected 1 blob row, got {len(blob_rows)}"

    # Verify reference count is 2
    ref_count = await blob_repo.get_reference_count(file1_data["sha256_checksum"])
    assert ref_count == 2, f"Expected reference count 2, got {ref_count}"

    # Verify two distinct audio_file rows exist, each pointing to the same blob
    file_count_result = await async_session.execute(
        select(AudioFile).where(AudioFile.blob_checksum == file1_data["sha256_checksum"])
    )
    file_rows = file_count_result.scalars().all()
    assert len(file_rows) == 2, f"Expected 2 file rows, got {len(file_rows)}"

    filenames = {f.filename for f in file_rows}
    assert filenames == {"alice_upload.mp3", "bob_upload.mp3"}

"""
Integration tests for the list user's uploaded files endpoint.
"""
import io
import os
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_async_db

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
    # Override the dependency to use our test session
    app.dependency_overrides[get_async_db] = lambda: async_session
    async with AsyncClient(app=app, base_url="http://test") as client:
        yield client
    # Clean up the override
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_list_user_files(client, fake_object_store):
    """Test that the list endpoint returns only the current user's files."""
    # Create two users
    # User 1
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "user1@example.com",
            "password": "password123"
        }
    )
    login1 = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "user1@example.com",
            "password": "password123"
        }
    )
    assert login1.status_code == 200
    token1 = login1.json()["access_token"]
    headers1 = {"Authorization": f"Bearer {token1}"}

    # User 2
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "user2@example.com",
            "password": "password123"
        }
    )
    login2 = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "user2@example.com",
            "password": "password123"
        }
    )
    assert login2.status_code == 200
    token2 = login2.json()["access_token"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    # User 1 uploads a file
    file_content1 = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    file1 = io.BytesIO(file_content1)
    file1.name = "user1.mp3"
    file1.content_type = "audio/mpeg"
    resp1 = await client.post(
        "/api/v1/uploads/upload",
        headers=headers1,
        files={"file": ("user1.mp3", file1, "audio/mpeg")}
    )
    assert resp1.status_code == 201
    file1_data = resp1.json()

    # User 2 uploads a file
    file_content2 = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    file2 = io.BytesIO(file_content2)
    file2.name = "user2.wav"
    file2.content_type = "audio/wav"
    resp2 = await client.post(
        "/api/v1/uploads/upload",
        headers=headers2,
        files={"file": ("user2.wav", file2, "audio/wav")}
    )
    assert resp2.status_code == 201
    file2_data = resp2.json()

    # Now, user 1 lists their files
    list_resp1 = await client.get(
        "/api/v1/uploads/files",
        headers=headers1
    )
    assert list_resp1.status_code == 200
    files1_data = list_resp1.json()
    assert len(files1_data["items"]) == 1
    assert files1_data["items"][0]["id"] == file1_data["id"]
    assert files1_data["items"][0]["filename"] == "user1.mp3"

    # User 2 lists their files
    list_resp2 = await client.get(
        "/api/v1/uploads/files",
        headers=headers2
    )
    assert list_resp2.status_code == 200
    files2_data = list_resp2.json()
    assert len(files2_data["items"]) == 1
    assert files2_data["items"][0]["id"] == file2_data["id"]
    assert files2_data["items"][0]["filename"] == "user2.wav"

    # Ensure that each user does not see the other's file
    assert files1_data["items"][0]["id"] != file2_data["id"]
    assert files2_data["items"][0]["id"] != file1_data["id"]
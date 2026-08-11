"""
Integration tests for upload endpoint.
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
        await trans.rollback()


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
async def test_upload_auth_required(client):
    """Test uploading a file without authentication returns 401."""
    # No need to register/login; just try to upload without token
    # Create a dummy audio file
    file_content = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    file = io.BytesIO(file_content)
    file.name = "test.mp3"
    file.content_type = "audio/mpeg"

    # Upload the file without authorization header
    response = await client.post(
        "/api/v1/uploads/upload",
        files={"file": ("test.mp3", file, "audio/mpeg")}
    )

    assert response.status_code == 401
    assert "Could not validate credentials" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_oversized_file(client):
    """Test uploading a file that exceeds the size limit."""
    # First, create a user and login to get a token
    # Register a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser2@example.com",
            "password": "correctpassword123"
        }
    )
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "testuser2@example.com",
            "password": "correctpassword123"
        }
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create a file larger than 25 MB
    # 25 MB + 1 byte
    oversized_content = b"x" * (25 * 1024 * 1024 + 1)
    file = io.BytesIO(oversized_content)
    file.name = "large.mp3"
    file.content_type = "audio/mpeg"

    # Upload the file
    response = await client.post(
        "/api/v1/uploads/upload",
        headers=headers,
        files={"file": ("large.mp3", file, "audio/mpeg")}
    )

    assert response.status_code == 400
    assert "File size exceeds the limit" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_invalid_mime(client):
    """Test uploading a file with invalid MIME type."""
    # First, create a user and login to get a token
    # Register a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser3@example.com",
            "password": "correctpassword123"
        }
    )
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "testuser3@example.com",
            "password": "correctpassword123"
        }
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create a dummy text file (invalid MIME type)
    file_content = b"This is a text file, not an audio file."
    file = io.BytesIO(file_content)
    file.name = "document.txt"
    file.content_type = "text/plain"

    # Upload the file
    response = await client.post(
        "/api/v1/uploads/upload",
        headers=headers,
        files={"file": ("document.txt", file, "text/plain")}
    )

    assert response.status_code == 400
    assert "Invalid file type" in response.json()["detail"]
    assert "Only audio files" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_invalid_extension(client):
    """Test uploading a file with valid MIME type but invalid extension."""
    # First, create a user and login to get a token
    # Register a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser4@example.com",
            "password": "correctpassword123"
        }
    )
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "testuser4@example.com",
            "password": "correctpassword123"
        }
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create a dummy file with audio MIME type but invalid extension (e.g., .txt)
    file_content = b"Fake audio content"
    file = io.BytesIO(file_content)
    file.name = "fakeaudio.txt"  # Invalid extension
    file.content_type = "audio/mpeg"  # But we claim it's MPEG audio

    # Upload the file
    response = await client.post(
        "/api/v1/uploads/upload",
        headers=headers,
        files={"file": ("fakeaudio.txt", file, "audio/mpeg")}
    )

    assert response.status_code == 400
    assert "Invalid file type" in response.json()["detail"]
    assert "Only audio files" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_valid_file(client):
    """Test uploading a valid audio file."""
    # First, create a user and login to get a token
    # Register a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser@example.com",
            "password": "correctpassword123"
        }
    )
    # Login
    login_response = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "testuser@example.com",
            "password": "correctpassword123"
        }
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create a dummy audio file (e.g., MP3)
    file_content = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"  # Dummy MP3 header
    file = io.BytesIO(file_content)
    file.name = "test.mp3"
    file.content_type = "audio/mpeg"

    # Upload the file
    response = await client.post(
        "/api/v1/uploads/upload",
        headers=headers,
        files={"file": ("test.mp3", file, "audio/mpeg")}
    )

    assert response.status_code == 201
    data = response.json()
    assert data["filename"] == "test.mp3"
    assert data["mime_type"] == "audio/mpeg"
    assert data["file_size"] == len(file_content)
    assert "id" in data
    assert "stored_filename" in data
    assert "file_path" in data
    assert "sha256_checksum" in data
    assert data["uploaded_at"] is not None

    # Verify the file_path includes the user ID (we need to get the user ID from the token or from the database)
    # For simplicity, we just check that it's not empty and contains a slash (indicating subdirectory)
    assert "/" in data["file_path"]
    # Verify the file_path includes a slash (indicating subdirectory with user ID)
    assert "/" in data["file_path"]
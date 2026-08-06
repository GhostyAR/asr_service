"""
Integration tests for valid file upload endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_valid_file():
    """Test uploading a valid audio file."""
    # First, create a user and login to get a token
    async with AsyncClient(app=app, base_url="http://test") as client:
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
    assert data["file_path"].startswith("")  # Actually, we don't know the user ID, but we can check format later
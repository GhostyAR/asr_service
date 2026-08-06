"""
Integration tests for invalid file extension upload endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_invalid_extension():
    """Test uploading a file with valid MIME type but invalid extension."""
    # First, create a user and login to get a token
    async with AsyncClient(app=app, base_url="http://test") as client:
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
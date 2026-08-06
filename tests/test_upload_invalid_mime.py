"""
Integration tests for invalid MIME type upload endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_invalid_mime():
    """Test uploading a file with invalid MIME type."""
    # First, create a user and login to get a token
    async with AsyncClient(app=app, base_url="http://test") as client:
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
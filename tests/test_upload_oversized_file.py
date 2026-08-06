"""
Integration tests for oversized file upload endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_oversized_file():
    """Test uploading a file that exceeds the size limit."""
    # First, create a user and login to get a token
    async with AsyncClient(app=app, base_url="http://test") as client:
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
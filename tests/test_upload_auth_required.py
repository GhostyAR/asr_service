"""
Integration tests for authentication required on upload endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_upload_auth_required():
    """Test uploading a file without authentication returns 401."""
    # No need to register/login; just try to upload without token
    async with AsyncClient(app=app, base_url="http://test") as client:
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
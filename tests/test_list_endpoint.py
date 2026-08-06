"""
Integration tests for the list user's uploaded files endpoint.
"""
import io
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_list_user_files():
    """Test that the list endpoint returns only the current user's files."""
    async with AsyncClient(app=app, base_url="http://test") as client:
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
        file_content2 = b"ID3\x03\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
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
        files1 = list_resp1.json()
        assert len(files1) == 1
        assert files1[0]["id"] == file1_data["id"]
        assert files1[0]["filename"] == "user1.mp3"

        # User 2 lists their files
        list_resp2 = await client.get(
            "/api/v1/uploads/files",
            headers=headers2
        )
        assert list_resp2.status_code == 200
        files2 = list_resp2.json()
        assert len(files2) == 1
        assert files2[0]["id"] == file2_data["id"]
        assert files2[0]["filename"] == "user2.wav"

        # Ensure that each user does not see the other's file
        assert files1[0]["id"] != file2_data["id"]
        assert files2[0]["id"] != file1_data["id"]
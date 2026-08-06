"""
Integration tests for user login endpoint.
"""
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_login_user_success():
    """Test successful user login."""
    # First, create a user
    async with AsyncClient(app=app, base_url="http://test") as client:
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "testuser@example.com",
                "password": "correctpassword123"
            }
        )

    # Now login with the correct credentials
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": "testuser@example.com",  # OAuth2 uses 'username' for email
                "password": "correctpassword123"
            }
        )

    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_login_user_wrong_password():
    """Test login with incorrect password."""
    # First, create a user
    async with AsyncClient(app=app, base_url="http://test") as client:
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "wrongpass@example.com",
                "password": "correctpassword123"
            }
        )

    # Try to login with wrong password
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": "wrongpass@example.com",
                "password": "wrongpassword456"
            }
        )

    assert response.status_code == 400
    assert "Incorrect email or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_login_user_nonexistent_email():
    """Test login with non-existent email."""
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "anypassword123"
            }
        )

    assert response.status_code == 400
    assert "Incorrect email or password" in response.json()["detail"]


@pytest.mark.asyncio
async def test_login_user_invalid_credentials_format():
    """Test login with malformed request."""
    async with AsyncClient(app=app, base_url="http://test") as client:
        # Missing password field
        response = await client.post(
            "/api/v1/auth/login",
            data={
                "username": "test@example.com"
                # Missing password
            }
        )

    # OAuth2PasswordRequestForm expects form data, so missing field might still process
    # but let's check what happens
    assert response.status_code in [400, 422]
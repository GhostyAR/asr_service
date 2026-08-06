"""
Integration tests for user registration endpoint.
"""
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_register_user_success():
    """Test successful user registration."""
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "securepassword123"
            }
        )

    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "newuser@example.com"
    assert "id" in data
    assert data["is_active"] == True
    assert "created_at" in data


@pytest.mark.asyncio
async def test_register_user_duplicate_email():
    """Test registering a user with an existing email."""
    # First, create a user
    async with AsyncClient(app=app, base_url="http://test") as client:
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "existing@example.com",
                "password": "firstpassword123"
            }
        )

    # Try to create another user with the same email
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "existing@example.com",  # Same email
                "password": "secondpassword123"
            }
        )

    assert response.status_code == 400
    assert "already exists" in response.json()["detail"]


@pytest.mark.asyncio
async def test_register_user_invalid_email():
    """Test registering a user with invalid email."""
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "invalid-email",  # Invalid email format
                "password": "password123"
            }
        )

    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_register_user_short_password():
    """Test registering a user with password too short."""
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "shortpass@example.com",
                "password": "123"  # Too short (min 8 chars)
            }
        )

    assert response.status_code == 422  # Validation error
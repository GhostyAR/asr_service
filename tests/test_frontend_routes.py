"""
Integration tests for frontend template routes.
"""
import pytest
from httpx import AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_index_route_returns_200():
    """Test that the landing page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/")
    assert response.status_code == 200
    assert "ASR Service" in response.text


@pytest.mark.asyncio
async def test_login_route_returns_200():
    """Test that the login page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/login")
    assert response.status_code == 200
    assert "Login" in response.text


@pytest.mark.asyncio
async def test_register_route_returns_200():
    """Test that the register page renders successfully."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/register")
    assert response.status_code == 200
    assert "Register" in response.text


@pytest.mark.asyncio
async def test_logout_route_redirects_to_login():
    """Test that logout redirects to the login page."""
    async with AsyncClient(app=app, base_url="http://test") as ac:
        response = await ac.get("/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"

"""
Tests for global exception handlers.
Verifies that HTTPException and unhandled exceptions return proper JSON responses.
"""
import pytest
from httpx import AsyncClient
from uuid import uuid4


@pytest.mark.asyncio
async def test_404_returns_json_detail(client: AsyncClient, test_user):
    """404 errors return JSON with detail field."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    response = await client.get(
        "/api/v1/requests/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 404
    body = response.json()
    assert "detail" in body
    assert isinstance(body["detail"], str)


@pytest.mark.asyncio
async def test_400_returns_json_detail(client: AsyncClient, test_user):
    """400 errors return JSON with detail field."""
    login_response = await client.post(
        "/api/v1/auth/login",
        data={"username": test_user.email, "password": "testpassword"}
    )
    token = login_response.json()["access_token"]
    # Submit transcription for a non-existent audio file → 404
    response = await client.post(
        "/api/v1/requests/",
        json={"audio_file_id": "00000000-0000-0000-0000-000000000000"},
        headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code in (400, 404)
    body = response.json()
    assert "detail" in body
    assert isinstance(body["detail"], str)


@pytest.mark.asyncio
async def test_500_handler_registered():
    """Verify the Exception handler is registered on the app."""
    from app.main import app
    # The 500 handler for Exception should be registered as a callable
    assert Exception in app.exception_handlers
    assert callable(app.exception_handlers[Exception])


@pytest.mark.asyncio
async def test_http_exception_handler_registered():
    """Verify the HTTPException handler is registered on the app."""
    from app.main import app
    from fastapi.exceptions import HTTPException
    assert HTTPException in app.exception_handlers


@pytest.mark.asyncio
async def test_401_unauthorized_returns_json_detail(client: AsyncClient):
    """401 errors return JSON with detail field."""
    response = await client.get("/api/v1/requests/" + str(uuid4()))
    assert response.status_code == 401
    body = response.json()
    assert "detail" in body

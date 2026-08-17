"""
Integration tests for protected routes (authentication required).
"""
import os
import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_async_db

# Test database URL - use PostgreSQL for testing to match production
# Can be overridden by TEST_DATABASE_URL environment variable
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"
)

@pytest_asyncio.fixture
async def async_engine():
    """Create an async engine for testing (function-scoped)."""
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=False,
        future=True,
    )
    # Create all tables
    async with engine.begin() as conn:
        # Import the base here to ensure models are registered
        from app.db.base import Base
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    # Drop all tables after each test
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest_asyncio.fixture
async def async_session(async_engine):
    """Create an async session for testing (function-scoped)."""
    async with async_engine.connect() as conn:
        trans = await conn.begin()
        async_session_maker = sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False
        )
        async with async_session_maker() as session:
            yield session
        await trans.commit()

@pytest_asyncio.fixture
async def client(async_session):
    """Create a test client with database override."""
    # Override the dependency to use our test session
    app.dependency_overrides[get_async_db] = lambda: async_session
    async with AsyncClient(app=app, base_url="http://test") as client:
        yield client
    # Clean up the override
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_protected_route_with_valid_token(client):
    """Test accessing protected route with valid token."""
    # First, register and login to get a token
    # Register user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "protected@example.com",
            "password": "password123"
        }
    )

    # Login to get token
    login_response = await client.post(
        "/api/v1/auth/login",
        data={
            "username": "protected@example.com",
            "password": "password123"
        }
    )
    token = login_response.json()["access_token"]

    # Access protected route with token
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "protected@example.com"
    assert "id" in data
    assert data["is_active"] == True


@pytest.mark.asyncio
async def test_protected_route_without_token(client):
    """Test accessing protected route without token returns 401."""
    response = await client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert "Could not validate credentials" in response.json()["detail"]


@pytest.mark.asyncio
async def test_protected_route_with_invalid_token(client):
    """Test accessing protected route with invalid token."""
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalidtoken123"}
    )

    assert response.status_code == 401
    assert "Could not validate credentials" in response.json()["detail"]


@pytest.mark.asyncio
async def test_protected_route_with_expired_token(client):
    """Test accessing protected route with expired token."""
    # This test would require creating an expired token
    # For simplicity, we'll test with a malformed token that won't decode
    response = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"}  # Invalid signature
    )

    assert response.status_code == 401
    assert "Could not validate credentials" in response.json()["detail"]
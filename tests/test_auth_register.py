"""
Integration tests for user registration endpoint.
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
async def test_register_user_success(client):
    """Test successful user registration."""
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
async def test_register_user_duplicate_email(client):
    """Test registering a user with an existing email."""
    # First, create a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "existing@example.com",
            "password": "firstpassword123"
        }
    )

    # Try to create another user with the same email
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
async def test_register_user_invalid_email(client):
    """Test registering a user with invalid email."""
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "invalid-email",  # Invalid email format
            "password": "password123"
        }
    )

    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_register_user_short_password(client):
    """Test registering a user with password too short."""
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "shortpass@example.com",
            "password": "123"  # Too short (min 8 chars)
        }
    )

    assert response.status_code == 422  # Validation error
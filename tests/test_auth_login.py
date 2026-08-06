"""
Integration tests for user login endpoint.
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
async def test_login_user_success(client):
    """Test successful user login."""
    # First, create a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "testuser@example.com",
            "password": "correctpassword123"
        }
    )

    # Now login with the correct credentials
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
async def test_login_user_wrong_password(client):
    """Test login with incorrect password."""
    # First, create a user
    await client.post(
        "/api/v1/auth/register",
        json={
            "email": "wrongpass@example.com",
            "password": "correctpassword123"
        }
    )

    # Try to login with wrong password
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
async def test_login_user_nonexistent_email(client):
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
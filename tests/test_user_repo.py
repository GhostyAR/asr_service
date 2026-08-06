"""
Unit tests for UserRepository using PostgreSQL test database.
"""
import os
import pytest
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.db.models.user import User
from app.db.repositories.user_repo import UserRepository
from app.schemas.user import UserCreate

# Test database URL - use PostgreSQL for testing to match production
# Can be overridden by TEST_DATABASE_URL environment variable
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"
)

@pytest.fixture(scope="session")
async def async_engine():
    """Create an async engine for testing (session-scoped)."""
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
    # Drop all tables at the end of test session
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.fixture
async def async_session(async_engine):
    """Create an async session for testing (function-scoped)."""
    # Begin a transaction
    async with async_engine.begin() as conn:
        # Start a transaction
        trans = await conn.begin()

        # Configure session to use this transaction
        async_session_maker = sessionmaker(
            bind=async_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

        async with async_session_maker() as session:
            # Bind the session to the connection and transaction
            # This allows us to rollback after each test
            yield session

        # Rollback the transaction to clean up
        await trans.rollback()

@pytest.mark.asyncio
async def test_create_user(async_session):
    """Test creating a new user."""
    repo = UserRepository(async_session)
    user_in = UserCreate(email="test@example.com", password="securepassword123")

    user = await repo.create(user_in, hashed_password="hashedpassword123")

    assert user.id is not None
    assert user.email == "test@example.com"
    assert user.hashed_password == "hashedpassword123"
    assert user.is_active == True


@pytest.mark.asyncio
async def test_get_by_email(async_session):
    """Test getting a user by email."""
    repo = UserRepository(async_session)

    # Create a user first
    user_in = UserCreate(email="test@example.com", password="securepassword123")
    created_user = await repo.create(user_in, hashed_password="hashedpassword123")

    # Retrieve the user by email
    user = await repo.get_by_email("test@example.com")

    assert user is not None
    assert user.id == created_user.id
    assert user.email == "test@example.com"


@pytest.mark.asyncio
async def test_get_by_email_not_found(async_session):
    """Test getting a non-existent user by email returns None."""
    repo = UserRepository(async_session)

    user = await repo.get_by_email("nonexistent@example.com")

    assert user is None


@pytest.mark.asyncio
async def test_get_user(async_session):
    """Test getting a user by ID."""
    repo = UserRepository(async_session)

    # Create a user first
    user_in = UserCreate(email="test@example.com", password="securepassword123")
    created_user = await repo.create(user_in, hashed_password="hashedpassword123")

    # Retrieve the user by ID
    user = await repo.get(str(created_user.id))

    assert user is not None
    assert user.id == created_user.id
    assert user.email == "test@example.com"


@pytest.mark.asyncio
async def test_get_user_not_found(async_session):
    """Test getting a non-existent user by ID returns None."""
    repo = UserRepository(async_session)

    user = await repo.get("non-existent-id")

    assert user is None


@pytest.mark.asyncio
async def test_get_multi_users(async_session):
    """Test getting multiple users with pagination."""
    repo = UserRepository(async_session)

    # Create multiple users
    for i in range(3):
        user_in = UserCreate(email=f"user{i}@example.com", password="password123")
        await repo.create(user_in, hashed_password=f"hashedpassword{i}")

    # Get first 2 users
    users = await repo.get_multi(skip=0, limit=2)

    assert len(users) == 2
    assert users[0].email == "user0@example.com"
    assert users[1].email == "user1@example.com"

    # Get next 2 users (should get 1 remaining)
    users = await repo.get_multi(skip=2, limit=2)

    assert len(users) == 1
    assert users[0].email == "user2@example.com"
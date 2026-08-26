"""
Shared test configuration and fixtures.
"""
import os
import pytest
import pytest_asyncio
from dotenv import load_dotenv
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

# Load test environment variables if .env.test exists
if os.path.exists(".env.test"):
    load_dotenv(".env.test")
else:
    # Set default test database environment variables
    # These can be overridden by actual environment variables
    os.environ.setdefault("POSTGRES_USER", "test_user")
    os.environ.setdefault("POSTGRES_PASSWORD", "test_pass")
    os.environ.setdefault("POSTGRES_DB", "test_db")
    os.environ.setdefault("POSTGRES_HOST", "localhost")
    os.environ.setdefault("POSTGRES_PORT", "5432")
    os.environ.setdefault("SECRET_KEY", "test-secret-key-for-testing")
    os.environ.setdefault("ALGORITHM", "HS256")
    os.environ.setdefault("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    os.environ.setdefault("ASR_SERVICE_URL", "http://localhost:8000")
    os.environ.setdefault("DEBUG", "True")
    os.environ.setdefault("S3_ENDPOINT", "http://localhost:9000")
    os.environ.setdefault("S3_ACCESS_KEY", "test-access-key")
    os.environ.setdefault("S3_SECRET_KEY", "test-secret-key")
    os.environ.setdefault("S3_BUCKET", "test-bucket")
    os.environ.setdefault("STAGING_DIR", "./staging_test")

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
async def db(async_session):
    """Provide a database session for tests (alias for async_session)."""
    yield async_session

@pytest.fixture
def fake_object_store(monkeypatch):
    """Route storage calls through FakeObjectStore (no real MinIO)."""
    from app.services import storage
    from tests.fake_object_store import FakeObjectStore
    fake = FakeObjectStore()
    monkeypatch.setattr(storage, "_client", fake)
    yield fake

@pytest_asyncio.fixture
async def client(async_session):
    """Create a test client with database override."""
    from app.main import app
    from app.db.session import get_async_db
    # Override the dependency to use our test session
    app.dependency_overrides[get_async_db] = lambda: async_session
    async with AsyncClient(app=app, base_url="http://test") as client:
        yield client
    # Clean up the override
    app.dependency_overrides.clear()

@pytest_asyncio.fixture
async def test_user(async_session):
    """Create a test user."""
    from app.db.models.user import User
    from app.db.repositories.user_repo import UserRepository
    from app.schemas.user import UserCreate
    from app.core.security import get_password_hash

    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="test@example.com", password="testpassword")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)
    return user

@pytest_asyncio.fixture
async def test_user2(async_session):
    """Create a second test user."""
    from app.db.models.user import User
    from app.db.repositories.user_repo import UserRepository
    from app.schemas.user import UserCreate
    from app.core.security import get_password_hash

    user_repo = UserRepository(async_session)
    user_in = UserCreate(email="test2@example.com", password="testpassword")
    hashed_password = get_password_hash(user_in.password)
    user = await user_repo.create(user_in, hashed_password)
    return user

@pytest_asyncio.fixture
async def test_audio_file(async_session, test_user):
    """Create a test audio file for the test user."""
    from app.db.models.audio_file import AudioFile
    from app.db.repositories.audio_file_repo import AudioFileRepository
    from app.db.repositories.audio_blob_repo import AudioBlobRepository
    from app.schemas.audio_file import AudioFileCreate

    checksum = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    # Create the blob first (content-addressable)
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        file_path=f"{test_user.id}/a1b2c3d4-e5f6-7890-g1h2-i3j4k5l6m7n8.mp3",
        file_size=1024,
        mime_type="audio/mpeg",
        sha256_checksum=checksum,
    )
    # Create the per-user file record referencing the blob
    audio_repo = AudioFileRepository(async_session)
    audio_file_in = AudioFileCreate(filename="test.mp3")
    audio_file = await audio_repo.create(
        obj_in=audio_file_in,
        user_id=str(test_user.id),
        blob_checksum=checksum,
    )
    return audio_file
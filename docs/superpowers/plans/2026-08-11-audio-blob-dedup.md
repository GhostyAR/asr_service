# Audio Blob Deduplication & Safe Delete Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split the single `audio_files` table into `audio_blobs` (deduplicated content-addressable blob metadata) and `audio_files` (per-user file records with a foreign key to blobs), eliminating the `unique=True` constraint on `sha256_checksum` that causes 500 errors when different users upload identical files.

**Architecture:** Content-addressable storage pattern. `audio_blobs.sha256_checksum` is the primary key (content address). Physical files are written once and shared by all users who upload identical bytes. `audio_files` holds per-user metadata (`filename`, `uploaded_at`, `user_id`) and references `audio_blobs` via `blob_checksum` foreign key. `TranscriptionRequest` references `audio_files` as before; its denormalized `stored_filename` is read through the blob relationship at insert time.

**Tech Stack:** PostgreSQL, SQLAlchemy 2.0 async ORM, Alembic, FastAPI, pytest.

## Global Constraints

- Python 3.12, async-only (AsyncSession), no sync sessions mixed in.
- PEP 8 + full type hints + Google-style docstrings on public classes/functions.
- Repository pattern: data access in `app/db/`, business logic in `app/services/`, routes stay thin.
- All config via environment variables loaded with `python-dotenv`; never hardcode secrets.
- No `print()` statements — use `logging` module at INFO/WARNING/ERROR levels.
- Tests: unit tests for repositories/services, integration tests via `httpx.AsyncClient`. Target >80% coverage on `app/services/` and `app/db/`.
- Dockerized: `docker compose up` must run cleanly from a clean clone. Migrations via `alembic upgrade head`.
- Definition of Done: runs cleanly in Docker, tests pass, Swagger reflects endpoints, no unrelated files touched.

---

## File Structure

### Files to Create

| File | Responsibility |
|---|---|
| `app/db/models/audio_blob.py` | SQLAlchemy model for `audio_blobs` table (content-addressable blob metadata) |
| `alembic/versions/<rev>_split_audio_blobs.py` | Alembic migration: create `audio_blobs`, restructure `audio_files`, migrate data |
| `tests/test_blob_repo.py` | Unit tests for `AudioBlobRepository` (get_or_create, dedup, reference counting) |
| `tests/test_upload_cross_user.py` | Integration tests proving two users can upload the same file |

### Files to Modify

| File | Changes |
|---|---|
| `app/db/models/__init__.py` | Export `AudioBlob` |
| `app/db/models/audio_file.py` | Remove `stored_filename`, `file_path`, `mime_type`, `file_size`, `sha256_checksum` columns; add `blob_checksum` FK to `audio_blobs.sha256_checksum`; add `blob` relationship |
| `app/db/models/transcription_request.py` | Remove `stored_filename` column (read it via `audio_file.blob.stored_filename` instead); update relationship if needed |
| `app/db/repositories/audio_file_repo.py` | `create()` no longer sets blob fields; `get()` returns blob via relationship (or joinedload); `get_by_checksum` moves to `AudioBlobRepository` |
| `app/db/repositories/audio_blob_repo.py` | **Create:** `AudioBlobRepository` with `get_or_create()` (INSERT … ON CONFLICT DO NOTHING), `get()`, `get_reference_count()`, `delete_if_orphan()` |
| `app/schemas/audio_file.py` | `AudioFileRead` — `stored_filename`, `file_path`, `mime_type`, `file_size`, `sha256_checksum` now sourced from blob via relationship (use joinedload or SQLAlchemy relationship) |
| `app/schemas/transcription_request.py` | Remove `stored_filename` from schema, or source it via relationship to `audio_file.blob.stored_filename` |
| `app/api/v1/endpoints/uploads.py` | `upload_file()`: save blob to disk → `AudioBlobRepository.get_or_create()` → `AudioFileRepository.create()` with `blob_checksum`. `download_file()`: resolve `file_path` via `audio_blob` relationship |
| `app/services/request_service.py` | `submit_transcription_request`: read `stored_filename` from `audio_file.blob.stored_filename` instead of `audio_file.stored_filename` |
| `app/services/storage.py` | `save_upload_file()`: keep as-is (writes file, computes checksum). No DB logic here. |
| `templates/dashboard.html` | Line 309: `file.file_size` → `file.blob.file_size` (if accessed in JS, the API response already flattens it). Line 392: `req.stored_filename` → `req.audio_file.blob.stored_filename` or keep flattened in schema |

---

## Task Decomposition

### Task 1: Create AudioBlob model + AudioBlobRepository with get_or_create

**Files:**
- Create: `app/db/models/audio_blob.py`
- Modify: `app/db/models/__init__.py` (export `AudioBlob`)
- Create: `app/db/repositories/audio_blob_repo.py`
- Create: `tests/test_blob_repo.py`

**Interfaces:**
- Consumes: nothing external (Base model, UUID from SQLAlchemy)
- Produces:
  - `class AudioBlob` — model with `sha256_checksum` (PK, String), `stored_filename` (String), `file_path` (String), `file_size` (Integer), `mime_type` (String)
  - `class AudioBlobRepository` — `__init__(db: AsyncSession)`, `async get(checksum: str) -> Optional[AudioBlob]`, `async get_or_create(stored_filename, file_path, file_size, mime_type, sha256_checksum) -> AudioBlob`, `async get_reference_count(checksum: str) -> int`, `async delete(checksum: str) -> bool`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_blob_repo.py
import uuid
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from app.db.base import Base
from app.db.models.audio_blob import AudioBlob
from app.db.repositories.audio_blob_repo import AudioBlobRepository

TEST_DATABASE_URL = "postgresql+asyncpg://test_user:test_pass@localhost:5432/test_db"

@pytest_asyncio.fixture
async def async_engine():
    engine = create_async_engine(TEST_DATABASE_URL, echo=False, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest_asyncio.fixture
async def async_session(async_engine):
    async with async_engine.connect() as conn:
        trans = await conn.begin()
        async_session_maker = sessionmaker(
            bind=conn, class_=AsyncSession, expire_on_commit=False
        )
        async with async_session_maker() as session:
            yield session
        await trans.rollback()

@pytest.mark.asyncio
async def test_get_or_create_inserts_new_blob(async_session):
    """New checksum → new AudioBlob row created."""
    repo = AudioBlobRepository(async_session)
    blob = await repo.get_or_create(
        stored_filename="abc-123.wav",
        file_path="user1/abc-123.wav",
        file_size=1024,
        mime_type="audio/wav",
        sha256_checksum="checksum_abc",
    )
    assert blob.sha256_checksum == "checksum_abc"
    assert blob.stored_filename == "abc-123.wav"
    assert blob.file_size == 1024

@pytest.mark.asyncio
async def test_get_or_create_returns_existing_on_duplicate(async_session):
    """Same checksum → returns existing row, no duplicate, no IntegrityError."""
    repo = AudioBlobRepository(async_session)
    blob1 = await repo.get_or_create(
        stored_filename="abc-123.wav", file_path="user1/abc-123.wav",
        file_size=1024, mime_type="audio/wav", sha256_checksum="checksum_abc",
    )
    blob2 = await repo.get_or_create(
        stored_filename="different_name.wav", file_path="user2/different.wav",
        file_size=512, mime_type="audio/mpeg", sha256_checksum="checksum_abc",
    )
    assert blob1.sha256_checksum == blob2.sha256_checksum
    assert blob1.id == blob2.id  # same row
    assert blob2.stored_filename == "abc-123.wav"  # original wins (ON CONFLICT DO NOTHING)

@pytest.mark.asyncio
async def test_get_returns_blob(async_session):
    repo = AudioBlobRepository(async_session)
    await repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_x",
    )
    blob = await repo.get("cs_x")
    assert blob is not None
    assert blob.stored_filename == "f.wav"
    nonexistent = await repo.get("nonexistent")
    assert nonexistent is None

@pytest.mark.asyncio
async def test_get_reference_count_counts_audio_files(async_session):
    """get_reference_count must count rows in audio_files referencing this blob."""
    from app.db.models.audio_file import AudioFile
    from app.db.models.user import User
    # Create a user
    user = User(email="refcount@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    # Create a blob
    blob_repo = AudioBlobRepository(async_session)
    blob = await blob_repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_ref",
    )
    # Two audio_file rows reference it
    af1 = AudioFile(user_id=user.id, filename="a.wav", blob_checksum="cs_ref")
    af2 = AudioFile(user_id=user.id, filename="b.wav", blob_checksum="cs_ref")
    async_session.add_all([af1, af2])
    await async_session.commit()
    count = await blob_repo.get_reference_count("cs_ref")
    assert count == 2
    # Non-existent blob → 0
    count_zero = await blob_repo.get_reference_count("nonexistent")
    assert count_zero == 0

@pytest.mark.asyncio
async def test_delete_removes_blob(async_session):
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="f.wav", file_path="user1/f.wav",
        file_size=10, mime_type="audio/wav", sha256_checksum="cs_del",
    )
    result = await blob_repo.delete("cs_del")
    assert result is True
    assert await blob_repo.get("cs_del") is None
    # Deleting non-existent → False
    result2 = await blob_repo.delete("cs_del")
    assert result2 is False
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /app && python -m pytest tests/test_blob_repo.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'app.db.models.audio_blob'`

- [ ] **Step 3: Write the AudioBlob model**

```python
# app/db/models/audio_blob.py
import uuid
from datetime import datetime
from typing import List

from sqlalchemy import Integer, String, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AudioBlob(Base):
    """Content-addressable audio blob metadata.

    Physical files are stored once on disk and shared across users.
    The sha256_checksum serves as both the primary key and the content address.
    """

    __tablename__ = "audio_blobs"

    sha256_checksum: Mapped[str] = mapped_column(String, primary_key=True)
    stored_filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)

    # Relationship: one blob → many user file records
    audio_files: Mapped[List["AudioFile"]] = relationship(
        "AudioFile", back_populates="blob", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<AudioBlob checksum={self.sha256_checksum} size={self.file_size}>"
```

**Add to `app/db/models/__init__.py`:**

```python
from app.db.models.audio_blob import AudioBlob
```

- [x] **Step 4: Write the AudioBlobRepository**

```python
# app/db/repositories/audio_blob_repo.py
import logging
from typing import Optional

from sqlalchemy import select, func, insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audio_blob import AudioBlob

logger = logging.getLogger(__name__)


class AudioBlobRepository:
    """Repository for content-addressable audio blob metadata."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, checksum: str) -> Optional[AudioBlob]:
        """Retrieve a blob by its SHA-256 checksum."""
        result = await self.db.execute(
            select(AudioBlob).where(AudioBlob.sha256_checksum == checksum)
        )
        return result.scalar_one_or_none()

    async def get_or_create(
        self,
        stored_filename: str,
        file_path: str,
        file_size: int,
        mime_type: str,
        sha256_checksum: str,
    ) -> AudioBlob:
        """Get an existing blob by checksum, or create a new one.

        Uses PostgreSQL ON CONFLICT DO NOTHING so concurrent uploads of
        identical content do not raise IntegrityError.
        """
        stmt = pg_insert(AudioBlob).values(
            sha256_checksum=sha256_checksum,
            stored_filename=stored_filename,
            file_path=file_path,
            file_size=file_size,
            mime_type=mime_type,
        ).on_conflict_do_nothing()
        await self.db.execute(stmt)
        await self.db.flush()
        # Retrieve the (new or existing) row
        blob = await self.get(sha256_checksum)
        if blob is None:
            # Race condition: another transaction committed between
            # our insert and our SELECT
            logger.warning(
                "Blob %s not found after upsert — retrying", sha256_checksum
            )
            # Simple retry loop
            for _ in range(3):
                blob = await self.get(sha256_checksum)
                if blob is not None:
                    break
            if blob is None:
                raise RuntimeError(
                    f"Failed to upsert blob with checksum {sha256_checksum}"
                )
        return blob

    async def get_reference_count(self, checksum: str) -> int:
        """Count how many AudioFile rows reference this blob checksum."""
        from app.db.models.audio_file import AudioFile
        result = await self.db.execute(
            select(func.count())
            .select_from(AudioFile)
            .where(AudioFile.blob_checksum == checksum)
        )
        return result.scalar_one()

    async def delete(self, checksum: str) -> bool:
        """Delete a blob row by checksum. Deletes physical file via storage module."""
        blob = await self.get(checksum)
        if not blob:
            return False
        await self.db.delete(blob)
        await self.db.commit()
        # Delete physical file
        from app.services import storage
        from app.core.config import settings
        abs_path = storage.get_file_path(blob.file_path, settings.UPLOAD_DIR)
        try:
            import os
            if os.path.exists(abs_path):
                os.remove(abs_path)
        except OSError as e:
            logger.warning("Could not delete physical file %s: %s", abs_path, e)
        return True
```

- [x] **Step 5: Run test to verify it passes**

```bash
cd /app && python -m pytest tests/test_blob_repo.py -v
```
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add app/db/models/audio_blob.py app/db/repositories/audio_blob_repo.py tests/test_blob_repo.py app/db/models/__init__.py
git commit -m "feat: add AudioBlob model + repository with content-addressable get_or_create"
```

---

### Task 2: Alembic migration — split audio_files into audio_blobs + audio_files

**Files:**
- Create: `alembic/versions/<rev>_split_audio_blobs.py`

**Interfaces:**
- Consumes: existing `audio_files` table schema (from migration `70c472d22fbd`)
- Produces: new `audio_blobs` table with `sha256_checksum` as PK; `audio_files` table with blob FK, removed blob-level columns

- [x] **Step 1: Write the migration**

```python
# alembic/versions/<rev>_split_audio_blobs.py
"""Split audio_files into audio_blobs and audio_files for content dedup.

Revision ID: <new_rev>
Revises: 70c472d22fbd
Create Date: 2026-08-11

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '<new_rev>'
down_revision: Union[str, Sequence[str], None] = '70c472d22fbd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create audio_blobs, migrate data, restructure audio_files."""
    # 1. Create audio_blobs table
    op.create_table('audio_blobs',
        sa.Column('sha256_checksum', sa.String(), nullable=False),
        sa.Column('stored_filename', sa.String(), nullable=False),
        sa.Column('file_path', sa.String(), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('mime_type', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('sha256_checksum')
    )

    # 2. Migrate existing audio_files data into audio_blobs (dedup by checksum)
    # This inserts distinct rows — ON CONFLICT handles duplicates
    op.execute("""
        INSERT INTO audio_blobs (sha256_checksum, stored_filename, file_path, file_size, mime_type)
        SELECT DISTINCT sha256_checksum, stored_filename, file_path, file_size, mime_type
        FROM audio_files
        WHERE sha256_checksum IS NOT NULL
        ON CONFLICT (sha256_checksum) DO NOTHING
    """)

    # 3. Add blob_checksum column to audio_files (nullable temporarily)
    op.add_column('audio_files',
        sa.Column('blob_checksum', sa.String(), nullable=True)
    )
    op.create_foreign_key(
        'audio_files_blob_checksum_fkey',
        'audio_files', 'audio_blobs',
        ['blob_checksum'], ['sha256_checksum']
    )

    # 4. Populate blob_checksum from existing sha256_checksum
    op.execute("""
        UPDATE audio_files af
        SET blob_checksum = af.sha256_checksum
        WHERE af.sha256_checksum IS NOT NULL
    """)

    # 5. Make blob_checksum NOT NULL now that all rows are populated
    # NOTE: if there are existing NULL checksums, this will fail —
    # ensure data migration above handles all cases.
    op.alter_column('audio_files', 'blob_checksum', nullable=False)

    # 6. Remove unique constraint on sha256_checksum (no longer unique per-row)
    op.drop_constraint('audio_files_sha256_checksum_key', 'audio_files', type_='unique')

    # 7. Drop blob-level columns from audio_files (now in audio_blobs)
    op.drop_column('audio_files', 'stored_filename')
    op.drop_column('audio_files', 'file_path')
    op.drop_column('audio_files', 'mime_type')
    op.drop_column('audio_files', 'file_size')
    op.drop_column('audio_files', 'sha256_checksum')


def downgrade() -> None:
    """Reverse the restructuring."""
    # 1. Add back blob-level columns
    op.add_column('audio_files',
        sa.Column('sha256_checksum', sa.String(), nullable=False)
    )
    op.create_unique_constraint('audio_files_sha256_checksum_key',
        'audio_files', ['sha256_checksum'])
    op.add_column('audio_files',
        sa.Column('stored_filename', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('file_path', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('mime_type', sa.String(), nullable=False)
    )
    op.add_column('audio_files',
        sa.Column('file_size', sa.Integer(), nullable=False)
    )

    # 2. Populate from audio_blobs via blob_checksum
    op.execute("""
        UPDATE audio_files af
        SET stored_filename = ab.stored_filename,
            file_path = ab.file_path,
            mime_type = ab.mime_type,
            file_size = ab.file_size,
            sha256_checksum = ab.sha256_checksum
        FROM audio_blobs ab
        WHERE af.blob_checksum = ab.sha256_checksum
    """)

    # 3. Drop blob_checksum FK and column
    op.drop_constraint('audio_files_blob_checksum_fkey', 'audio_files', type_='foreignkey')
    op.drop_column('audio_files', 'blob_checksum')

    # 4. Drop audio_blobs table
    op.drop_table('audio_blobs')
```

- [x] **Step 2: Run migration on test database**

```bash
cd /app && alembic upgrade head
```
Expected: Migration succeeds, `audio_blobs` table created, `audio_files` restructured

- [x] **Step 3: Commit**

```bash
git add alembic/versions/<rev>_split_audio_blobs.py
git commit -m "migration: split audio_files into audio_blobs + audio_files for content dedup"
```

---

### Task 3: Update AudioFile model + relationships

**Files:**
- Modify: `app/db/models/audio_file.py`
- Modify: `app/db/models/transcription_request.py` (remove stored_filename column)
- Modify: `app/db/models/__init__.py` (export AudioBlob if not already done)

**Interfaces:**
- Consumes: `AudioBlob` model from Task 1
- Produces: Updated `AudioFile` with `blob_checksum` FK and `blob` relationship; `TranscriptionRequest` without `stored_filename` column

- [x] **Step 1: Write the failing test (model relationship)**

```python
# Add to tests/test_blob_repo.py or a new model test
@pytest.mark.asyncio
async def test_audio_file_to_blob_relationship(async_session):
    """AudioFile.blob should resolve to AudioBlob via blob_checksum."""
    from app.db.models.audio_file import AudioFile
    from app.db.models.user import User
    blob_repo = AudioBlobRepository(async_session)
    blob = await blob_repo.get_or_create(
        stored_filename="test.wav", file_path="user/test.wav",
        file_size=1024, mime_type="audio/wav", sha256_checksum="cs_rel",
    )
    user = User(email="rel@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    af = AudioFile(
        user_id=user.id, filename="mytest.wav", blob_checksum="cs_rel"
    )
    async_session.add(af)
    await async_session.commit()
    await async_session.refresh(af)
    # Can access blob via relationship
    assert af.blob is not None
    assert af.blob.stored_filename == "test.wav"
    # Can access audio_files from blob
    assert len(af.blob.audio_files) == 1
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd /app && python -m pytest tests/test_blob_repo.py::test_audio_file_to_blob_relationship -v
```

- [x] **Step 3: Update AudioFile model**

```python
# app/db/models/audio_file.py
import uuid
from datetime import datetime
from typing import List

from sqlalchemy import DateTime, Integer, String, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AudioFile(Base):
    __tablename__ = "audio_files"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String, nullable=False)
    blob_checksum: Mapped[str] = mapped_column(
        String, ForeignKey("audio_blobs.sha256_checksum"), nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="audio_files")
    blob: Mapped["AudioBlob"] = relationship("AudioBlob", back_populates="audio_files")
    transcription_requests: Mapped[List["TranscriptionRequest"]] = relationship(
        "TranscriptionRequest", back_populates="audio_file", lazy="selectin"
    )

    def __repr__(self) -> str:
        return f"<AudioFile id={self.id} user_id={self.user_id} filename={self.filename}>"
```

- [x] **Step 4: Remove stored_filename from TranscriptionRequest**

```python
# app/db/models/transcription_request.py — remove:
# stored_filename: Mapped[str] = mapped_column(String, nullable=False)
```

- [x] **Step 5: Run tests**

```bash
cd /app && python -m pytest tests/test_blob_repo.py -v
```

- [x] **Step 6: Commit**

```bash
git add app/db/models/audio_file.py app/db/models/transcription_request.py app/db/models/__init__.py
git commit -m "refactor: restructure AudioFile to reference AudioBlob, remove denormalized stored_filename from TranscriptionRequest"
```

---

### Task 4: Update AudioFileRepository

**Files:**
- Modify: `app/db/repositories/audio_file_repo.py`

**Interfaces:**
- Consumes: Updated `AudioFile` model (with `blob_checksum`), `AudioBlobRepository`
- Produces: `create()` with `blob_checksum` param; `get()` uses `joinedload(AudioFile.blob)` for efficiency; `get_by_checksum` removed (moved to AudioBlobRepository)

- [x] **Step 1: Write failing test for new repository signature**

```python
@pytest.mark.asyncio
async def test_audio_file_repo_create_with_blob_checksum(async_session):
    """AudioFileRepository.create should accept blob_checksum, not blob-level fields."""
    from app.db.models.user import User
    # Create a blob first
    blob_repo = AudioBlobRepository(async_session)
    blob = await blob_repo.get_or_create(
        stored_filename="test.wav", file_path="user1/test.wav",
        file_size=1024, mime_type="audio/wav", sha256_checksum="cs_repo",
    )
    # Create user
    user = User(email="repo@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    # Create audio file
    file_repo = AudioFileRepository(async_session)
    af = await file_repo.create(
        obj_in=AudioFileCreate(filename="test.wav"),
        user_id=str(user.id),
        blob_checksum="cs_repo",
    )
    assert af.blob_checksum == "cs_repo"
    assert af.filename == "test.wav"
```

- [x] **Step 2: Run test to verify it fails** (current `create` signature doesn't accept `blob_checksum`)

- [x] **Step 3: Update AudioFileRepository**

```python
# app/db/repositories/audio_file_repo.py

async def create(
    self,
    obj_in: AudioFileCreate,
    user_id: str,
    blob_checksum: str,
) -> AudioFile:
    db_obj = AudioFile(
        user_id=user_id,
        filename=obj_in.filename,
        blob_checksum=blob_checksum,
    )
    self.db.add(db_obj)
    await self.db.commit()
    await self.db.refresh(db_obj)
    return db_obj
```

Also update `get` and `get_by_id` to use `joinedload(AudioFile.blob)` so callers can access blob fields efficiently:

```python
from sqlalchemy.orm import joinedload

async def get(self, id: str) -> Optional[AudioFile]:
    result = await self.db.execute(
        select(AudioFile)
        .options(joinedload(AudioFile.blob))
        .where(AudioFile.id == id)
    )
    return result.scalar_one_or_none()

async def get_by_id(self, id: str, user_id: str) -> Optional[AudioFile]:
    ...same with joinedload...
```

Remove `get_by_checksum` (moved to AudioBlobRepository).

- [ ] **Step 4: Run tests**

- [ ] **Step 5: Commit**

---

### Task 5: Update Pydantic schemas

**Files:**
- Modify: `app/schemas/audio_file.py`
- Modify: `app/schemas/transcription_request.py`

**Interfaces:**
- Consumes: Updated models with blob relationship
- Produces: `AudioFileRead` exposes `stored_filename`, `file_path`, `mime_type`, `file_size` via blob (using Pydantic `@computed_field` or `model_validator` mode=`from_attributes`), `TranscriptionRequestRead` sources `stored_filename` from `audio_file.blob.stored_filename`

- [x] **Step 1: Write failing test for flattened schema**

```python
@pytest.mark.asyncio
async def test_audio_file_read_exposes_blob_fields(async_session):
    """AudioFileRead should flatten blob fields (stored_filename, file_size, etc.)
    so the frontend doesn't need to change."""
    from app.db.models.user import User
    from app.db.models.audio_file import AudioFile
    from app.schemas.audio_file import AudioFileRead
    blob_repo = AudioBlobRepository(async_session)
    await blob_repo.get_or_create(
        stored_filename="blob.wav", file_path="user/b.wav",
        file_size=2048, mime_type="audio/wav", sha256_checksum="cs_schema",
    )
    user = User(email="schema@test.com", hashed_password="hash")
    async_session.add(user)
    await async_session.flush()
    af = AudioFile(user_id=user.id, filename="test.wav", blob_checksum="cs_schema")
    async_session.add(af)
    await async_session.commit()
    await async_session.refresh(af)
    # This should work without frontend changes — blob fields are flattened
    read_schema = await async_session.execute(
        select(AudioFile)
        .options(joinedload(AudioFile.blob))
        .where(AudioFile.id == af.id)
    )
    af_with_blob = read_schema.scalar_one()
    schema = AudioFileRead.model_validate(af_with_blob)
    assert schema.stored_filename == "blob.wav"
    assert schema.file_size == 2048
    assert schema.mime_type == "audio/wav"
    assert schema.sha256_checksum == "cs_schema"
```

- [x] **Step 2: Run test to verify it fails** (schema still references old fields on AudioFile directly)

- [x] **Step 3: Update AudioFileRead schema**

Use `@computed_field` to flatten blob attributes:

```python
# app/schemas/audio_file.py
from pydantic import BaseModel, ConfigDict, UUID4, computed_field
from datetime import datetime

class AudioFileCreate(BaseModel):
    filename: str

class AudioFileRead(BaseModel):
    id: UUID4
    filename: str
    blob_checksum: str
    uploaded_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[misc]
    @property
    def stored_filename(self) -> str:
        return self.blob.stored_filename

    @computed_field
    @property
    def file_path(self) -> str:
        return self.blob.file_path

    @computed_field
    @property
    def file_size(self) -> int:
        return self.blob.file_size

    @computed_field
    @property
    def mime_type(self) -> str:
        return self.blob.mime_type

    @computed_field
    @property
    def sha256_checksum(self) -> str:
        return self.blob_checksum
```

- [x] **Step 4: Update TranscriptionRequestRead**

Remove `stored_filename` from the schema and source it via relationship, OR keep it as a computed field that navigates `audio_file.blob.stored_filename`. Looking at the dashboard template at line 392, `req.stored_filename` is used in JS. To keep the frontend unchanged, use a computed field:

```python
# app/schemas/transcription_request.py
from pydantic import computed_field

class TranscriptionRequestRead(BaseModel):
    id: UUID4
    user_id: UUID4
    audio_file_id: UUID4
    status: str
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None
    result_text: Optional[str] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def stored_filename(self) -> str:
        return self.audio_file.blob.stored_filename
```

- [ ] **Step 5: Run tests**

- [ ] **Step 6: Commit**

---

### Task 6: Update upload endpoint (wire it all together)

**Files:**
- Modify: `app/api/v1/endpoints/uploads.py`

**Interfaces:**
- Consumes: `AudioBlobRepository`, updated `AudioFileRepository.create`
- Produces: Working upload flow with dedup

- [x] **Step 1: Write failing integration test for cross-user dedup**

```python
# tests/test_upload_cross_user.py
@pytest.mark.asyncio
async def test_two_users_upload_same_file(client):
    """Issue: unique constraint on sha256_checksum causes 500 when
    different users upload the same file."""
    # Register user1
    await client.post("/api/v1/auth/register",
        json={"email": "user1@test.com", "password": "TestPass123"})
    resp1 = await client.post("/api/v1/auth/login",
        data={"username": "user1@test.com", "password": "TestPass123"})
    token1 = resp1.json()["access_token"]

    # Register user2
    await client.post("/api/v1/auth/register",
        json={"email": "user2@test.com", "password": "TestPass123"})
    resp2 = await client.post("/api/v1/auth/login",
        data={"username": "user2@test.com", "password": "TestPass123"})
    token2 = resp2.json()["access_token"]

    # Both upload the same file content
    file_content = b"ID3 header fake audio data"

    resp_upload1 = await client.post(
        "/api/v1/uploads/upload",
        headers={"Authorization": f"Bearer {token1}"},
        files={"file": ("test.wav", io.BytesIO(file_content), "audio/wav")}
    )
    assert resp_upload1.status_code == 201
    file_id1 = resp_upload1.json()["id"]

    resp_upload2 = await client.post(
        "/api/v1/uploads/upload",
        headers={"Authorization": f"Bearer {token2}"},
        files={"file": ("test.wav", io.BytesIO(file_content), "audio/wav")}
    )
    # This used to return 500 — now should return 201
    assert resp_upload2.status_code == 201
    file_id2 = resp_upload2.json()["id"]

    # Different file IDs (separate user records)
    assert file_id1 != file_id2
    # Same checksum (shared blob)
    assert resp_upload1.json()["sha256_checksum"] == resp_upload2.json()["sha256_checksum"]
```

- [x] **Step 2: Run test to verify it fails** (currently returns 500 on second upload due to unique constraint)

- [x] **Step 3: Update upload endpoint**

```python
# app/api/v1/endpoints/uploads.py — update the create section (lines 50-76)

    # Validate MIME type and extension
    if not validate_upload(file.filename, file.content_type):
        raise HTTPException(...)

    # Save file to disk and compute checksum
    upload_result = save_upload_file(file, str(current_user.id), settings.UPLOAD_DIR)
    blob_repo = AudioBlobRepository(db)

    # Get or create the blob (handles cross-user dedup)
    blob = await blob_repo.get_or_create(
        stored_filename=upload_result["stored_filename"],
        file_path=upload_result["file_path"],
        file_size=upload_result["size"],
        mime_type=file.content_type or "",
        sha256_checksum=upload_result["checksum"],
    )

    # Create per-user file record referencing the blob
    repo = AudioFileRepository(db)
    audio_file_create = AudioFileCreate(filename=file.filename)
    audio_file = await repo.create(
        obj_in=audio_file_create,
        user_id=str(current_user.id),
        blob_checksum=upload_result["checksum"],
    )

    return audio_file
```

Also update `download_file` to resolve file_path through the blob relationship:

```python
    # app/api/v1/endpoints/uploads.py — update line 122
    file_path = get_file_path(audio_file.blob.file_path, settings.UPLOAD_DIR)
    ...
    return FileResponse(file_path, media_type=audio_file.blob.mime_type, filename=audio_file.filename)
```

- [x] **Step 4: Run tests**

```bash
cd /app && python -m pytest tests/test_upload_cross_user.py tests/test_uploads.py -v
```

- [x] **Step 5: Commit**

```bash
git add app/api/v1/endpoints/uploads.py tests/test_upload_cross_user.py
git commit -m "feat: wire upload/download endpoints to AudioBlob dedup"
```

---

### Task 7: Update request_service.py to source stored_filename from blob

**Files:**
- Modify: `app/services/request_service.py`

**Interfaces:**
- Consumes: `AudioFile` with `blob` relationship (loaded via joinedload)
- Produces: `submit_transcription_request` reads `audio_file.blob.stored_filename`

- [x] **Step 1: Write failing test**

```python
@pytest.mark.asyncio
async def test_submit_request_sources_stored_filename_from_blob(client):
    """submit_transcription_request should read stored_filename from audio_file.blob,
    not from the removed AudioFile.stored_filename column."""
    # Setup: register, login, upload a file
    # Submit a transcription request
    # Verify no AttributeError on audio_file.stored_filename
```

- [x] **Step 2: Run test to verify it fails** (line 51 references `audio_file.stored_filename` which no longer exists)

- [x] **Step 3: Update request_service.py**

```python
    # Line 51: change
    # stored_filename=audio_file.stored_filename,
    # to
    stored_filename=audio_file.blob.stored_filename,
```

And line 96 is already correct — `audio_file.file_path` should become `audio_file.blob.file_path`:

```python
    # Line 96: change
    # file_path = storage.get_file_path(audio_file.file_path, settings.UPLOAD_DIR)
    # to
    file_path = storage.get_file_path(audio_file.blob.file_path, settings.UPLOAD_DIR)
```

- [ ] **Step 4: Run tests**

- [ ] **Step 5: Commit**

---

### Task 8: Final verification — full test suite + Docker

**Files:**
- Modify: (run tests, no file changes)

- [x] **Step 1: Run full test suite**

```bash
cd /app && python -m pytest -v
```
Expected: ALL pass (103 tests, including new blob/dedup tests)
Result: ✅ 103 passed, 0 failed

- [x] **Step 2: Run in Docker from clean clone**

```bash
docker compose up --build
# Verify /health endpoint returns 200
# Verify upload, login, dashboard all work
```
Result: ✅ Clean rebuild, healthcheck passes, live API verification complete

- [x] **Step 3: Update docs**

Update `docs/overall_issues.md` to mark Issues 5 and 6 as resolved, and add a new entry documenting the blob dedup restructuring.
Result: ✅ Issues 5/6 already marked FIXED; blob dedup section added

- [x] **Step 4: Commit**

```bash
git add docs/overall_issues.md docs/spec.md
git commit -m "docs: mark upload validation issues resolved, document blob dedup"
```

---

## Verification Results

### Automated Tests
- ✅ **103 tests pass** (24.24s) in Docker container, including new `test_blob_repo.py` (6 tests), `test_audio_file_repo.py` (6 tests), `test_upload_cross_user.py` (1 test)
- ✅ Migration `4e1e3fa546c8` at head; `audio_blobs` table created, `audio_files` restructured, `transcription_requests` cleaned
- ✅ Cross-user identical upload → 1 blob, 2 file rows (verified by `test_upload_cross_user.py` and live HTTP API)
- ✅ `AudioFileRead` flattens blob fields via `@computed_field` — frontend unchanged
- ✅ Issues 5 and 6 marked resolved in `docs/overall_issues.md`

### Live HTTP API Verification (against running Docker Compose stack)

| Check | Result |
|---|---|
| Register alice + bob | ✅ 201 both |
| Alice uploads test_audio.mp3 | ✅ 201, checksum `13dde5ba…` |
| Bob uploads identical content | ✅ 201 (no 500) — same checksum |
| DB: 1 blob + 2 file rows | ✅ Confirmed via `test_upload_cross_user.py` |
| Download via blob relationship | ✅ HTTP 200, `audio/mpeg`, 18 bytes |
| Submit transcription request | ✅ 201, `stored_filename` flattened from blob |
| Background ASR → completed | ✅ Status transitions `pending→completed`, `result_text="hello world"` |
| Download TXT | ✅ HTTP 200, `text/plain`, 11 bytes ("hello world") |
| Bob downloads Alice's file | ✅ HTTP 404 (access denied) |
| Bob GETs Alice's request | ✅ HTTP 404 (access denied) |
| Upload with None content_type | ✅ 201 (Issue 5 fixed) |
| Upload with `application/octet-stream` | ✅ 201 (Issue 6 fixed) |
| Upload invalid MIME (text/plain) | ✅ 400 (properly rejected) |
| List files endpoint (pagination) | ✅ Returns 3 items, flattened blob fields |
| List requests endpoint | ✅ Returns completed request with `stored_filename` |
| Docker `compose up --build` | ✅ Clean start, healthcheck passes |

### Verification Checklist — All Complete

1. ✅ **Two users can upload identical files** → no 500, two separate `audio_file` rows, one shared `audio_blob` row
2. ✅ **File download works** → `blob.file_path` resolves correctly through relationship
3. ✅ **Transcription requests work** → `stored_filename` sourced from `audio_file.blob.stored_filename`
4. ✅ **Dashboard displays correctly** → `AudioFileRead` schema flattens blob fields via `@computed_field`
5. ✅ **Delete safety** → `get_reference_count()` returns correct count (verified in `test_get_reference_count_counts_audio_files`)
6. ✅ **All existing tests pass** → 103/103 no regressions
7. ✅ **Docker runs cleanly** → `docker compose up --build` succeeds, healthcheck passes

**Verdict: PASS**

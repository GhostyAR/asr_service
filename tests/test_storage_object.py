"""Unit tests for the object-storage implementation of app.services.storage.

Uses FakeObjectStore (no real MinIO). validate_upload tests stay in
tests/test_storage.py and are unaffected.
"""
import hashlib
import io
import os

from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services import storage
from tests.fake_object_store import FakeObjectStore


class FakeUploadFile:
    """Duck-typed stand-in for fastapi.UploadFile."""
    def __init__(self, filename: str, data: bytes, content_type="audio/mpeg"):
        self.filename = filename
        self.content_type = content_type
        self.file = io.BytesIO(data)


@pytest.fixture(autouse=True)
def isolated_staging_dir(tmp_path, monkeypatch):
    """Point STAGING_DIR at a fresh temp dir so tests never share state."""
    monkeypatch.setattr(settings, "STAGING_DIR", str(tmp_path))
    yield str(tmp_path)


@pytest.fixture
def store(monkeypatch):
    fake = FakeObjectStore()
    monkeypatch.setattr(storage, "_client", fake)
    yield fake


@pytest.mark.asyncio
async def test_save_upload_file_uploads_object(store):
    data = b"hello audio"
    result = await storage.save_upload_file(FakeUploadFile("song.mp3", data), "user-1")
    checksum = hashlib.sha256(data).hexdigest()
    assert result["checksum"] == checksum
    assert result["size"] == len(data)
    assert result["file_path"] == f"{checksum}.mp3"
    assert result["stored_filename"] == f"{checksum}.mp3"
    assert store.objects[f"{checksum}.mp3"] == data


@pytest.mark.asyncio
async def test_save_upload_file_dedup_skips_put(store):
    data = b"duplicate content"
    first = await storage.save_upload_file(FakeUploadFile("a.mp3", data), "user-1")
    second = await storage.save_upload_file(FakeUploadFile("b.mp3", data), "user-2")
    assert first["file_path"] == second["file_path"]
    assert len(store.put_calls) == 1  # second upload skipped the put


@pytest.mark.asyncio
async def test_save_upload_file_oversize_raises_and_cleans_temp(store, isolated_staging_dir):
    with pytest.raises(storage.FileSizeExceeded):
        await storage.save_upload_file(
            FakeUploadFile("big.mp3", b"x" * 1024), "user-1", max_size=100
        )
    assert os.listdir(isolated_staging_dir) == []  # temp file removed by context manager
    assert store.objects == {}


@pytest.mark.asyncio
async def test_staged_blob_file_yields_matching_content(store, isolated_staging_dir):
    data = b"staged audio payload"
    key = hashlib.sha256(data).hexdigest() + ".mp3"
    store.objects[key] = data
    blob = SimpleNamespace(file_path=key, stored_filename=key,
                           sha256_checksum=hashlib.sha256(data).hexdigest())
    async with storage.staged_blob_file(blob) as path:
        with open(path, "rb") as f:
            assert f.read() == data
        assert os.path.dirname(path) == isolated_staging_dir
        assert path.endswith(".mp3")
    assert os.path.exists(path) is False  # cleaned up on exit


@pytest.mark.asyncio
async def test_staged_blob_file_checksum_mismatch_raises(store):
    store.objects["deadbeef.mp3"] = b"tampered"
    blob = SimpleNamespace(file_path="deadbeef.mp3", stored_filename="deadbeef.mp3",
                           sha256_checksum="0" * 64)
    with pytest.raises(storage.BlobIntegrityError):
        async with storage.staged_blob_file(blob) as path:
            pass


@pytest.mark.asyncio
async def test_staged_blob_file_cleans_up_on_asr_failure(store):
    data = b"payload"
    key = hashlib.sha256(data).hexdigest() + ".wav"
    store.objects[key] = data
    blob = SimpleNamespace(file_path=key, stored_filename=key,
                           sha256_checksum=hashlib.sha256(data).hexdigest())
    with pytest.raises(RuntimeError):
        async with storage.staged_blob_file(blob) as path:
            raise RuntimeError("simulated ASR failure")
    assert os.path.exists(path) is False


@pytest.mark.asyncio
async def test_stream_blob_returns_chunks(store):
    data = b"chunky"
    key = "abc.mp3"
    store.objects[key] = data
    chunks = []
    async for chunk in await storage.stream_blob(key):
        chunks.append(chunk)
    assert b"".join(chunks) == data


@pytest.mark.asyncio
async def test_delete_object_removes_and_is_best_effort(store):
    store.objects["gone.mp3"] = b"x"
    await storage.delete_object("gone.mp3")
    assert "gone.mp3" not in store.objects
    await storage.delete_object("never-existed.mp3")  # must not raise


def test_sweep_staging_dir_removes_stale_files(isolated_staging_dir):
    stale = os.path.join(isolated_staging_dir, "leftover.tmp")
    keep_dir = os.path.join(isolated_staging_dir, "subdir")
    os.makedirs(keep_dir)
    with open(stale, "w") as f:
        f.write("junk")
    removed = storage.sweep_staging_dir()
    assert removed == 1
    assert not os.path.exists(stale)
    assert os.path.isdir(keep_dir)  # directories untouched

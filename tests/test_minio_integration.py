"""Integration tests against the real MinIO container.

Skipped unless RUN_MINIO_TESTS=1, e.g.:
    docker compose exec -e RUN_MINIO_TESTS=1 app pytest tests/test_minio_integration.py -v

These exercise signing, dedup, streaming, and deletion against real S3
semantics that fakes can't reproduce. They never touch the database.
Run them BEFORE the full suite; afterwards restart the app container
(the full suite drops tables — see CLAUDE.md).
"""
import asyncio
import hashlib
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MINIO_TESTS") != "1",
    reason="Real-MinIO integration tests require RUN_MINIO_TESTS=1",
)


class FakeUploadFile:
    def __init__(self, filename: str, data: bytes, content_type="audio/mpeg"):
        self.filename = filename
        self.content_type = content_type
        self.file = __import__("io").BytesIO(data)


def unique_data(tag: str) -> bytes:
    return f"integration-payload-{tag}-{uuid.uuid4().hex}".encode()


@pytest.mark.asyncio
async def test_put_get_roundtrip():
    from app.services import storage
    data = unique_data("roundtrip")
    result = await storage.save_upload_file(FakeUploadFile("t.mp3", data), "itest-user")
    chunks = []
    async for chunk in await storage.stream_blob(result["file_path"]):
        chunks.append(chunk)
    assert b"".join(chunks) == data
    await storage.delete_object(result["file_path"])
    with pytest.raises(FileNotFoundError):
        await storage.stream_blob(result["file_path"])


@pytest.mark.asyncio
async def test_dedup_single_object():
    from app.services import storage
    data = unique_data("dedup")
    r1 = await storage.save_upload_file(FakeUploadFile("a.flac", data), "u1")
    r2 = await storage.save_upload_file(FakeUploadFile("b.flac", data), "u2")
    assert r1["file_path"] == r2["file_path"]
    await storage.delete_object(r1["file_path"])  # cleanup


@pytest.mark.asyncio
async def test_staged_blob_file_verifies_checksum():
    from types import SimpleNamespace
    from app.services import storage
    data = unique_data("staging")
    result = await storage.save_upload_file(FakeUploadFile("s.ogg", data), "u1")
    blob = SimpleNamespace(
        file_path=result["file_path"],
        stored_filename=result["stored_filename"],
        sha256_checksum=result["checksum"],
    )
    async with storage.staged_blob_file(blob) as path:
        with open(path, "rb") as f:
            assert f.read() == data
    # mismatch case
    bad = SimpleNamespace(file_path=result["file_path"],
                          stored_filename=result["stored_filename"],
                          sha256_checksum="0" * 64)
    with pytest.raises(storage.BlobIntegrityError):
        async with storage.staged_blob_file(bad) as p:
            pass
    await storage.delete_object(result["file_path"])  # cleanup

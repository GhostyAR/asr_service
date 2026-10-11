"""In-memory stand-in mirroring app.services.storage._ObjectStoreClient."""
from pathlib import Path


class FakeGetResult:
    def __init__(self, data: bytes):
        self._data = data

    def stream(self):
        async def _gen():
            mid = len(self._data) // 2
            for part in (self._data[:mid], self._data[mid:]):
                if part:
                    yield part
        return _gen()


class FakeObjectStore:
    """Dict-backed object store. Keys map to bytes."""

    def __init__(self):
        self.objects = {}
        self.put_calls = []  # list of (key, content_type)

    async def exists(self, key: str) -> bool:
        return key in self.objects

    async def put_from_path(self, key: str, path, content_type=None):
        self.objects[key] = Path(path).read_bytes()
        self.put_calls.append((key, content_type))

    async def get_stream(self, key: str):
        if key not in self.objects:
            raise FileNotFoundError(key)
        return FakeGetResult(self.objects[key]).stream()

    async def delete(self, key: str):
        self.objects.pop(key, None)

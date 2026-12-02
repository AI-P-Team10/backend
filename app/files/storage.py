"""파일 저장소.

서비스 코드는 `Storage` 인터페이스만 사용한다. 지금은 로컬 디스크(`LocalStorage`)에 저장하고,
나중에 S3 등으로 바꿀 때는 구현체를 추가하고 `get_storage()`만 바꾼다.
key 는 저장소 안의 상대 경로이며 DB `files.path` 에 그대로 저장된다 (예: `2026/12/<uuid>.jpg`).
"""

from pathlib import Path
from typing import Annotated, Protocol

import anyio
from fastapi import Depends

from app.core.config import settings


class Storage(Protocol):
    async def save(self, key: str, data: bytes) -> None: ...

    async def read(self, key: str) -> bytes | None:
        """없으면 None."""
        ...

    async def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError(f"저장소 밖을 가리키는 key: {key}")
        return path

    async def save(self, key: str, data: bytes) -> None:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await anyio.to_thread.run_sync(_write)

    async def read(self, key: str) -> bytes | None:
        path = self._path(key)

        def _read() -> bytes | None:
            return path.read_bytes() if path.is_file() else None

        return await anyio.to_thread.run_sync(_read)

    async def delete(self, key: str) -> None:
        path = self._path(key)
        await anyio.to_thread.run_sync(lambda: path.unlink(missing_ok=True))


def get_storage() -> Storage:
    return LocalStorage(settings.UPLOAD_DIR)


StorageDep = Annotated[Storage, Depends(get_storage)]

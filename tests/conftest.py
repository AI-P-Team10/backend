"""테스트 공통 픽스처.

- 실제 PostgreSQL 테스트 DB(TEST_DATABASE_URL)를 사용한다. `docker compose up -d db` 필요.
- 세션 시작 시 테이블을 새로 만들고, 각 테스트는 트랜잭션 안에서 실행 후 롤백한다.
  → 테스트끼리 데이터가 섞이지 않는다. 테스트 안에서 commit() 해도 savepoint 라 롤백된다.
"""

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import settings
from app.db.models import Base
from app.db.session import get_db
from app.files.storage import LocalStorage, get_storage
from app.main import app


@pytest.fixture(scope="session")
async def engine() -> AsyncGenerator[AsyncEngine, None]:
    engine = create_async_engine(settings.TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    """업로드 파일은 테스트마다 임시 폴더에 저장된다."""
    return LocalStorage(tmp_path / "uploads")


@pytest.fixture
async def client(db: AsyncSession, storage: LocalStorage) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_storage] = lambda: storage
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()

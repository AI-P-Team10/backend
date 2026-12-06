"""테스트 공통 픽스처.

- 실제 PostgreSQL 테스트 DB(TEST_DATABASE_URL)를 사용한다. `docker compose up -d db` 필요.
- 세션 시작 시 테이블을 새로 만들고, 각 테스트는 트랜잭션 안에서 실행 후 롤백한다.
  → 테스트끼리 데이터가 섞이지 않는다. 테스트 안에서 commit() 해도 savepoint 라 롤백된다.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.ai_reports.generator import GenerationError, ReportInput, get_report_generator
from app.ai_reports.schemas import AiReportContent
from app.auth.tokens import create_access_token
from app.core.config import Settings, settings
from app.db.models import Base
from app.db.session import get_db, get_session_factory
from app.files.storage import LocalStorage, get_storage
from app.main import app


@pytest.fixture
def bearer_headers(monkeypatch: pytest.MonkeyPatch) -> Callable[[int | None], dict[str, str]]:
    monkeypatch.setenv("JWT_SECRET", "pytest-only-signing-key-with-at-least-32-bytes")
    monkeypatch.setattr("app.auth.tokens.settings", Settings())

    def headers_for(user_id: int | None) -> dict[str, str]:
        if user_id is None:
            return {}
        return {"Authorization": f"Bearer {create_access_token(user_id)}"}

    return headers_for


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


FAKE_CONTENT = {
    "photo_summary": "배관 아래 바닥에 액체가 고여 있음",
    "photo_matches": True,
    "title": "배관 연결부 하부 액체 누출 의심",
    "report_summary": "배관 연결부 아래 액체 고임 · A동 / 펌프 P-02",
    "accident_type": "화학물질 누출·접촉",
    "observations": [{"text": "바닥에 액체가 있음", "source": "photo", "certainty": "confirmed"}],
    "hazards": [{"category": "media", "text": "미끄러짐 위험"}],
    "risk": {"likelihood": "medium", "severity": "medium", "reason": "정보 부족"},
    "immediate_actions": ["주변 접근 통제"],
    "check_items": ["누출 물질 확인"],
    "limitations": None,
}


class FakeGenerator:
    """실제 VLM 대신 쓰는 생성기. error 를 지정하면 실패를 흉내낸다."""

    model_name = "fake-vlm"

    def __init__(self) -> None:
        self.calls: list[ReportInput] = []
        self.error: str | None = None
        self.delay: float = 0  # 초. 느린 생성을 흉내낸다

    async def generate(self, data: ReportInput) -> AiReportContent:
        self.calls.append(data)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise GenerationError(self.error)
        return AiReportContent.model_validate(FAKE_CONTENT)


@pytest.fixture
def generator() -> FakeGenerator:
    return FakeGenerator()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    """업로드 파일은 테스트마다 임시 폴더에 저장된다."""
    return LocalStorage(tmp_path / "uploads")


@pytest.fixture
async def client(
    db: AsyncSession, storage: LocalStorage, generator: FakeGenerator
) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db

    @asynccontextmanager
    async def test_session() -> AsyncIterator[AsyncSession]:
        yield db  # 백그라운드 작업도 테스트 세션을 쓴다 (끝나면 롤백)

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_session_factory] = lambda: test_session
    app.dependency_overrides[get_report_generator] = lambda: generator
    app.dependency_overrides[get_storage] = lambda: storage
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()

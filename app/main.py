import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.db.models  # noqa: F401  전체 모델 등록 (FK가 다른 도메인 테이블을 찾을 수 있게)
from app.actions.router import router as actions_router
from app.ai_reports.generator import get_report_generator
from app.ai_reports.router import router as ai_reports_router
from app.ai_reports.service import generate_ai_report, pending_report_ids
from app.auth.router import router as auth_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.dashboard.router import router as dashboard_router
from app.db.session import SessionLocal
from app.files.router import router as files_router
from app.files.service import delete_orphan_files
from app.files.storage import get_storage
from app.health.router import router as health_router
from app.info_requests.router import router as info_requests_router
from app.master.router import router as master_router
from app.reports.router import router as reports_router
from app.users.router import router as users_router

setup_logging()
logger = logging.getLogger(__name__)


async def _resume_pending_ai_reports() -> None:
    """재시작 전에 못 만든 AI 보고서를 이어서 생성한다 (재시작하면 BackgroundTasks 가 사라짐)."""
    try:
        async with SessionLocal() as db:
            report_ids = await pending_report_ids(db)
    except Exception:
        logger.exception("대기 중인 AI 보고서 조회 실패")
        return
    if report_ids:
        logger.info("대기 중인 AI 보고서 %d건 생성 재개", len(report_ids))
    # 한 건이 실패해도 나머지는 계속 생성한다.
    # 주의: 생성 잠금은 프로세스 안에서만 동작한다. uvicorn 워커를 여러 개 띄우면 워커마다
    # 같은 제보를 다시 생성하므로, 지금처럼 워커 1개로 실행한다.
    for report_id in report_ids:
        try:
            await generate_ai_report(
                report_id,
                session_factory=SessionLocal,
                generator=get_report_generator(),
                storage=get_storage(),
            )
        except Exception:
            logger.exception("AI 보고서 생성 재개 실패 (report_id=%s)", report_id)


async def _cleanup_orphan_files_forever() -> None:
    """제보에 연결되지 않은 업로드 사진을 서버 시작 때와 그 뒤 주기적으로 지운다."""
    while True:
        try:
            async with SessionLocal() as db:
                deleted = await delete_orphan_files(db, get_storage(), now=datetime.now(UTC))
            if deleted:
                logger.info("연결되지 않은 업로드 사진 %d개 삭제", deleted)
        except Exception:
            logger.exception("연결되지 않은 업로드 사진 정리 실패")
        await asyncio.sleep(settings.ORPHAN_FILE_CLEANUP_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    tasks = [
        asyncio.create_task(_resume_pending_ai_reports()),
        asyncio.create_task(_cleanup_orphan_files_forever()),
    ]
    yield
    for task in tasks:
        task.cancel()


# debug=True 면 Starlette 가 500 에러를 HTML 트레이스백으로 내려 공통 에러 형식이 깨진다.
# 트레이스백은 로그로 확인한다.
app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)
register_exception_handlers(app)  # CORS 보다 먼저: 500 응답에도 CORS 헤더가 붙게

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_router = APIRouter(prefix=settings.API_V1_PREFIX)
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(master_router)
api_router.include_router(reports_router)
api_router.include_router(files_router)
api_router.include_router(ai_reports_router)
api_router.include_router(info_requests_router)
api_router.include_router(users_router)
api_router.include_router(dashboard_router)
api_router.include_router(actions_router)

app.include_router(api_router)

import logging

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.db.models  # noqa: F401  전체 모델 등록 (FK가 다른 도메인 테이블을 찾을 수 있게)
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.files.router import router as files_router
from app.health.router import router as health_router
from app.reports.router import router as reports_router

logging.basicConfig(level=logging.INFO)

# debug=True 면 Starlette 가 500 에러를 HTML 트레이스백으로 내려 공통 에러 형식이 깨진다.
# 트레이스백은 로그로 확인한다.
app = FastAPI(title=settings.APP_NAME)
register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_router = APIRouter(prefix=settings.API_V1_PREFIX)
api_router.include_router(health_router)
api_router.include_router(reports_router)
api_router.include_router(files_router)
# 새 도메인 라우터는 여기에 추가: api_router.include_router(users_router)

app.include_router(api_router)

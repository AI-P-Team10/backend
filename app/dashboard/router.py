from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BeforeValidator

from app.auth.dependencies import ManagerUser
from app.dashboard import service
from app.dashboard.schemas import DashboardDailyResponse, DashboardSummaryResponse
from app.db.session import DbSession

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _validate_days(value: object) -> object:
    if isinstance(value, str) and not (value.isascii() and value.isdecimal()):
        raise ValueError("days는 정수여야 합니다.")
    return value


@router.get("/summary", summary="관리자 대시보드 요약")
async def get_summary(user: ManagerUser, db: DbSession) -> DashboardSummaryResponse:
    return await service.get_summary(db, user)


@router.get("/daily", summary="관리자 대시보드 일별 접수 현황")
async def get_daily(
    user: ManagerUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=31), BeforeValidator(_validate_days)] = 7,
) -> DashboardDailyResponse:
    return await service.get_daily(db, user, days)

from fastapi import APIRouter

from app.actions import service
from app.actions.schemas import ActionSaveResponse, ActionUpdate, FinalReportResponse
from app.auth.dependencies import ManagerUser
from app.db.session import DbSession

router = APIRouter(prefix="/reports", tags=["actions"])


@router.put("/{report_id}/action", summary="현장 조치 기록 저장")
async def save_action(
    report_id: str, data: ActionUpdate, user: ManagerUser, db: DbSession
) -> ActionSaveResponse:
    return await service.save_action(db, report_id, user, data)


@router.get("/{report_id}/final-report", summary="완료 보고서 조회")
async def get_final_report(report_id: str, user: ManagerUser, db: DbSession) -> FinalReportResponse:
    return await service.get_final_report(db, report_id, user)

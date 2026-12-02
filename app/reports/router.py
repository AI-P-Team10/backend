from fastapi import APIRouter

from app.auth.dependencies import CurrentUser
from app.db.session import DbSession
from app.reports import service
from app.reports.schemas import ReportDetailResponse

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/{report_id}", summary="제보 상세")
async def get_report(report_id: str, user: CurrentUser, db: DbSession) -> ReportDetailResponse:
    """작업자는 본인 제보만, 관리자는 같은 사업장 제보를 조회한다. report_id 는 제보 코드(R-001)."""
    return await service.get_report_detail(db, report_id, user)

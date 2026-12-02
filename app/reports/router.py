from fastapi import APIRouter, status

from app.auth.dependencies import CurrentUser, WorkerUser
from app.db.session import DbSession
from app.reports import service
from app.reports.schemas import ReportCreate, ReportCreateResponse, ReportDetailResponse

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", status_code=status.HTTP_201_CREATED, summary="제보 제출")
async def create_report(
    body: ReportCreate, user: WorkerUser, db: DbSession
) -> ReportCreateResponse:
    """작업자만. 사진은 먼저 `POST /files`로 올리고 받은 id를 `file_ids`에 넣는다.
    AI 보고서 생성 상태는 `ai_status`(pending → succeeded / failed)로 제보 상세에서 확인한다."""
    report = await service.create_report(db, user, body)
    return ReportCreateResponse(
        id=report.code, status=report.status, ai_status=report.ai_status,
        created_at=report.created_at,
    )  # fmt: skip


@router.get("/{report_id}", summary="제보 상세")
async def get_report(report_id: str, user: CurrentUser, db: DbSession) -> ReportDetailResponse:
    """작업자는 본인 제보만, 관리자는 같은 사업장 제보를 조회한다. report_id 는 제보 코드(R-001)."""
    return await service.get_report_detail(db, report_id, user)

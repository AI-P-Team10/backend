from fastapi import APIRouter

from app.ai_reports import service
from app.ai_reports.schemas import AiReportVersionList
from app.auth.dependencies import ManagerUser
from app.db.session import DbSession

# 경로는 제보 아래에 있지만 AI 보고서 도메인이라 라우터를 따로 둔다
router = APIRouter(prefix="/reports/{report_id}/ai-reports", tags=["ai-reports"])


@router.get("", summary="AI 보고서 버전 목록")
async def list_ai_reports(report_id: str, user: ManagerUser, db: DbSession) -> AiReportVersionList:
    """관리자만, 같은 사업장 제보. A04 「수정 이력」에 쓴다. 오래된 순 (v1 = AI 초안).
    AI 생성 버전은 `model`, 관리자 수정 버전은 `created_by`와 `based_on_version`이 채워진다.
    AI 보고서가 아직 없으면(생성 중·실패) 빈 목록이다."""
    return await service.list_versions(db, report_id, user)

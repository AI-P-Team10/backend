from fastapi import APIRouter, status

from app.ai_reports import service
from app.ai_reports.schemas import (
    AiReportDetailResponse,
    AiReportRevisionCreate,
    AiReportVersionItem,
    AiReportVersionList,
)
from app.auth.dependencies import CurrentUser, ManagerUser
from app.db.session import DbSession

# 경로는 제보 아래에 있지만 AI 보고서 도메인이라 라우터를 따로 둔다
router = APIRouter(prefix="/reports/{report_id}/ai-reports", tags=["ai-reports"])


@router.get("", summary="AI 보고서 버전 목록")
async def list_ai_reports(report_id: str, user: ManagerUser, db: DbSession) -> AiReportVersionList:
    """관리자만, 같은 사업장 제보. A04 「수정 이력」에 쓴다. 오래된 순 (v1 = AI 초안).
    AI 생성 버전은 `model`, 관리자 수정 버전은 `created_by`와 `based_on_version`이 채워진다.
    AI 보고서가 아직 없으면(생성 중·실패) 빈 목록이다."""
    return await service.list_versions(db, report_id, user)


@router.get("/{version}", summary="AI 보고서 특정 버전")
async def get_ai_report(
    report_id: str, version: int, user: CurrentUser, db: DbSession
) -> AiReportDetailResponse:
    """제보 상세와 같은 권한 (작업자 본인 제보, 관리자 같은 사업장).
    「생성 당시 AI 보고서 · v1」 모달, 모바일 AI 보고서 모달, 타임라인 `ref.version`으로 연다.
    `content`는 「현장 유해·위험요인 보고서」 양식이고 `risk.level`은 서버가 계산한 값이다.
    `content.photo_matches`가 false 면 사진과 설명이 다를 수 있다는 경고를 보여준다."""
    return await service.get_version(db, report_id, version, user)


@router.post(
    "/{version}/revisions", status_code=status.HTTP_201_CREATED, summary="AI 보고서 수정 저장"
)
async def create_revision(
    report_id: str, version: int, data: AiReportRevisionCreate, user: ManagerUser, db: DbSession
) -> AiReportVersionItem:
    """관리자만, 같은 사업장 제보. A04 「보고서 수정」 저장.
    `{version}`(고친 기준 버전)은 그대로 두고 새 버전(`manager_edit`)을 만든다.
    `content`는 GET 으로 받은 본문 전체를 고쳐서 보낸다.
    `risk.level`은 보내도 무시하고 서버가 계산한다.
    제보 제목이 수정본 제목으로 바뀌고 타임라인에 「보고서 수정」이 남는다.
    완료된 제보이거나 AI 보고서를 다시 생성하는 중이면 409."""
    return await service.create_revision(db, report_id, version, data, user)

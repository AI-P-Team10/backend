from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Query, status

from app.ai_reports.generator import ReportGeneratorDep
from app.ai_reports.service import generate_ai_report
from app.auth.dependencies import CurrentUser, ManagerUser, WorkerUser
from app.core.schemas import Page
from app.db.session import DbSession, SessionFactory
from app.files.storage import StorageDep
from app.reports import service
from app.reports.schemas import (
    ReportAcknowledgeResponse,
    ReportCreate,
    ReportCreateResponse,
    ReportDetailResponse,
    ReportListItem,
    ReportListQuery,
    ReportSubmissionResponse,
)
from app.timeline.schemas import TimelineResponse

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", status_code=status.HTTP_201_CREATED, summary="제보 제출")
async def create_report(
    body: ReportCreate,
    user: WorkerUser,
    db: DbSession,
    background: BackgroundTasks,
    session_factory: SessionFactory,
    generator: ReportGeneratorDep,
    storage: StorageDep,
) -> ReportCreateResponse:
    """작업자만. 사진은 먼저 `POST /files`로 올리고 받은 id를 `file_ids`에 넣는다.
    AI 보고서 생성 상태는 `ai_status`(pending → succeeded / failed)로 제보 상세에서 확인한다."""
    report = await service.create_report(db, user, body)
    # 응답을 보낸 뒤 AI 보고서 생성 (약 45초). 결과는 제보 상세의 ai_status 로 확인
    background.add_task(
        generate_ai_report,
        report.id,
        session_factory=session_factory,
        generator=generator,
        storage=storage,
    )
    return ReportCreateResponse(
        id=report.code, status=report.status, ai_status=report.ai_status,
        created_at=report.created_at,
    )  # fmt: skip


@router.get("", summary="제보 목록")
async def list_reports(
    query: Annotated[ReportListQuery, Query()], user: CurrentUser, db: DbSession
) -> Page[ReportListItem]:
    """작업자는 본인 제보만, 관리자는 같은 사업장 제보를 접수 최신순으로 본다.
    예) 내 제보 처리 중 탭 `?status=in_progress`, 날짜별 팝업 `?from=2026-11-24&to=2026-11-24`"""
    return await service.list_reports(db, user, query)


@router.get("/{report_id}", summary="제보 상세")
async def get_report(report_id: str, user: CurrentUser, db: DbSession) -> ReportDetailResponse:
    """작업자는 본인 제보만, 관리자는 같은 사업장 제보를 조회한다. report_id 는 제보 코드(R-001)."""
    return await service.get_report_detail(db, report_id, user)


@router.get("/{report_id}/submission", summary="작업자 제출 원본")
async def get_report_submission(
    report_id: str, user: CurrentUser, db: DbSession
) -> ReportSubmissionResponse:
    """「작업자 제출 보고서」 모달. 타임라인 SUBMITTED(`ref.kind = submission`)로 연다.
    처음 제출한 위치·설비·설명과 원본 사진 전체(제출 순서). 추가 제출 사진은 들어가지 않는다.
    권한은 제보 상세와 같다: 작업자는 본인 제보, 관리자는 같은 사업장 제보."""
    return await service.get_report_submission(db, report_id, user)


@router.get("/{report_id}/timeline", summary="진행 타임라인")
async def get_report_timeline(report_id: str, user: CurrentUser, db: DbSession) -> TimelineResponse:
    """오래된 순. 각 이벤트의 `ref`(kind + id 또는 version)로 해당 모달을 연다.
    권한은 제보 상세와 같다: 작업자는 본인 제보, 관리자는 같은 사업장 제보."""
    return await service.get_report_timeline(db, report_id, user)


@router.post("/{report_id}/acknowledge", summary="관리자 제보 확인")
async def acknowledge_report(
    report_id: str, user: ManagerUser, db: DbSession
) -> ReportAcknowledgeResponse:
    """관리자만, 같은 사업장 제보. 미확인이면 검토 중으로 바꾸고 타임라인에 확인 기록을 남긴다.
    이미 확인된 제보는 그대로 200 이라, 상세를 처음 열 때마다 호출해도 된다."""
    return await service.acknowledge_report(db, report_id, user)

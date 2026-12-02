import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_reports.models import AiReport, AiReportSource
from app.core.errors import AppError, ErrorCode
from app.files.models import File, FileKind
from app.files.service import file_url, get_attachable_files
from app.info_requests.models import InfoResponse
from app.reports.models import AiStatus, Report, ReportStatus
from app.reports.schemas import (
    InfoResponseRef,
    LatestAiReport,
    PhotoRef,
    ReportCreate,
    ReportDetailResponse,
    ReportTimes,
)
from app.timeline.models import EventType
from app.timeline.service import add_event
from app.users.models import User, UserRole


def ensure_can_view(report: Report, user: User) -> None:
    """작업자는 본인 제보만, 관리자는 같은 사업장 제보만 볼 수 있다."""
    if user.role == UserRole.WORKER and report.reporter_id != user.id:
        raise AppError(ErrorCode.FORBIDDEN, "본인이 등록한 제보만 볼 수 있습니다.")
    if user.role == UserRole.MANAGER and report.site_id != user.site_id:
        raise AppError(ErrorCode.FORBIDDEN, "다른 사업장의 제보입니다.")


async def get_report_by_code(db: AsyncSession, code: str) -> Report:
    report = await db.scalar(select(Report).where(Report.code == code))
    if report is None:
        raise AppError(ErrorCode.NOT_FOUND, "제보를 찾을 수 없습니다.")
    return report


async def get_viewable_report(db: AsyncSession, code: str, user: User) -> Report:
    """다른 제보 API에서도 쓰는 공통 조회: 없으면 404, 권한 없으면 403."""
    report = await get_report_by_code(db, code)
    ensure_can_view(report, user)
    return report


async def get_report_detail(db: AsyncSession, code: str, user: User) -> ReportDetailResponse:
    report = await get_viewable_report(db, code, user)

    reporter = await db.get(User, report.reporter_id)
    assignee = await db.get(User, report.assignee_id) if report.assignee_id else None

    latest_ai = await db.scalar(
        select(AiReport)
        .where(AiReport.report_id == report.id)
        .order_by(AiReport.version.desc())
        .limit(1)
    )
    ai_generated_at = await db.scalar(
        select(func.max(AiReport.created_at)).where(
            AiReport.report_id == report.id, AiReport.source == AiReportSource.AI
        )
    )
    photo = await db.scalar(
        select(File)
        .where(File.report_id == report.id, File.kind == FileKind.ORIGINAL)
        .order_by(File.sort_order, File.id)
        .limit(1)
    )
    info_responses = (
        await db.scalars(
            select(InfoResponse)
            .where(InfoResponse.report_id == report.id)
            .order_by(InfoResponse.created_at)
        )
    ).all()

    return ReportDetailResponse(
        id=report.code,
        title=report.title,
        status=report.status,
        ai_status=report.ai_status,
        awaiting_info=report.awaiting_info,
        location=report.location_text,
        equipment=report.equipment_text,
        reporter=reporter,
        assignee=assignee,
        times=ReportTimes(
            submitted_at=report.submitted_at,
            ai_generated_at=ai_generated_at,
            acknowledged_at=report.acknowledged_at,
        ),
        photo=PhotoRef(id=photo.id, url=file_url(photo.id)) if photo else None,
        latest_ai_report=LatestAiReport.from_model(latest_ai) if latest_ai else None,
        info_responses=[InfoResponseRef.model_validate(r) for r in info_responses],
    )


def report_code(report_id: int) -> str:
    """제보 코드: R-001, R-002 ... (DB id 기준이라 중복·경쟁 조건이 없다)."""
    return f"R-{report_id:03d}"


def _draft_title(description: str) -> str:
    """AI 보고서 전까지 목록에 보일 임시 제목 (설명 앞부분). AI 생성 후 보고서 제목으로 바뀐다."""
    first_line = description.splitlines()[0]
    return first_line if len(first_line) <= 30 else first_line[:30] + "…"


async def create_report(db: AsyncSession, user: User, data: ReportCreate) -> Report:
    """제보 제출 흐름
    1. 사진 확인: 본인이 올렸고 아직 연결 안 된 사진인지 (아니면 400)
    2. 제보 저장: 상태 unreviewed(미확인), AI 상태 pending(생성 대기)
    3. 코드 부여: id 가 정해진 뒤 R-<id>
    4. 사진 연결: files.report_id, 원본(original), 올린 순서
    5. 타임라인: SUBMITTED
    6. 한 번에 commit
    AI 보고서 생성은 commit 이후 백그라운드에서 시작한다 (router → ai_reports.service).
    """
    files = await get_attachable_files(db, user, data.file_ids)

    now = datetime.now(UTC)
    report = Report(
        code=f"tmp-{uuid.uuid4().hex[:16]}",  # id 가 정해지기 전 임시 값 (unique 제약 때문)
        site_id=user.site_id,
        reporter_id=user.id,
        location_text=data.location,
        equipment_text=data.equipment,
        description=data.description,
        title=_draft_title(data.description),
        # 생성 시 초기값. 이후 상태 변경은 change_status() 로만 한다
        status=ReportStatus.UNREVIEWED,
        ai_status=AiStatus.PENDING,
        submitted_at=now,
        created_at=now,
    )
    db.add(report)
    await db.flush()
    report.code = report_code(report.id)

    for order, file in enumerate(files):
        file.report_id = report.id
        file.kind = FileKind.ORIGINAL
        file.sort_order = order

    place = f"{data.location} / {data.equipment}" if data.equipment else data.location
    await add_event(
        db,
        report_id=report.id,
        type=EventType.SUBMITTED,
        actor_id=user.id,
        detail=f"{place} · 사진 {len(files)}장 첨부",
        ref_kind="submission",
    )
    await db.commit()
    return report

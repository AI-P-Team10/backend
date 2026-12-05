import uuid
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_reports.models import AiReport, AiReportSource
from app.core.errors import AppError, ErrorCode
from app.core.schemas import KST, Page, UserRef
from app.files.models import FileKind
from app.files.service import (
    file_url,
    get_attachable_files,
    get_report_cover_photo,
    get_report_original_photos,
)
from app.info_requests.models import InfoResponse
from app.reports.models import AiStatus, Report, ReportStatus
from app.reports.schemas import (
    InfoResponseRef,
    LatestAiReport,
    PhotoRef,
    ReportAcknowledgeResponse,
    ReportCreate,
    ReportDetailResponse,
    ReportListItem,
    ReportListQuery,
    ReportSubmissionResponse,
    ReportTimes,
)
from app.reports.status import change_status
from app.timeline.models import EventType
from app.timeline.schemas import TimelineResponse
from app.timeline.service import add_event, list_events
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
    photo = await get_report_cover_photo(db, report.id)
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
        ai_error=report.ai_error,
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


async def get_report_submission(
    db: AsyncSession, code: str, user: User
) -> ReportSubmissionResponse:
    """작업자 제출 원본: 처음 제출한 위치·설비·설명과 원본 사진 전체. 권한은 제보 상세와 같다."""
    report = await get_viewable_report(db, code, user)
    reporter = await db.get(User, report.reporter_id)
    photos = await get_report_original_photos(db, report.id)
    return ReportSubmissionResponse(
        report_id=report.code,
        submitted_at=report.submitted_at,
        reporter=reporter,
        photos=[PhotoRef(id=p.id, url=file_url(p.id)) for p in photos],
        location=report.location_text,
        equipment=report.equipment_text,
        description=report.description,
    )


def _kst_start(day: date) -> datetime:
    """KST 날짜의 0시. DB 시각(UTC)과 비교할 수 있게 시간대를 붙인다."""
    return datetime.combine(day, time.min, tzinfo=KST)


def _escape_like(text: str) -> str:
    """검색어의 %, _ 를 글자 그대로 찾도록 이스케이프한다."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_reports(
    db: AsyncSession, user: User, query: ReportListQuery
) -> Page[ReportListItem]:
    """제보 목록 (W07, A02, 날짜별 팝업)
    1. 볼 수 있는 범위: 작업자는 본인 제보, 관리자는 같은 사업장 제보 (ensure_can_view 와 같은 기준)
    2. 필터: 상태, 검색어(제목·위치·설비, 대소문자 무시), 접수일 기간(KST 날짜, to 포함)
    3. 정렬: 접수 최신순. 같은 시각이면 나중에 만든 제보 먼저
    4. 같은 조건으로 전체 개수(total)를 세고, page/size 만큼 잘라 돌려준다
    """
    conditions = []
    if user.role == UserRole.WORKER:
        conditions.append(Report.reporter_id == user.id)
    else:
        conditions += [Report.site_id == user.site_id, Report.is_draft.is_(False)]

    if query.status:
        conditions.append(Report.status == query.status)
    if query.q and (keyword := query.q.strip()):
        pattern = f"%{_escape_like(keyword)}%"
        conditions.append(
            or_(
                Report.title.ilike(pattern, escape="\\"),
                Report.location_text.ilike(pattern, escape="\\"),
                Report.equipment_text.ilike(pattern, escape="\\"),
            )
        )
    if query.date_from:
        conditions.append(Report.created_at >= _kst_start(query.date_from))
    if query.date_to:  # to 날짜 하루 전체를 포함: 다음 날 0시 미만
        conditions.append(Report.created_at < _kst_start(query.date_to + timedelta(days=1)))

    total = await db.scalar(select(func.count()).select_from(Report).where(*conditions))
    rows = await db.execute(
        select(Report, User)
        .join(User, User.id == Report.reporter_id)
        .where(*conditions)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .offset((query.page - 1) * query.size)
        .limit(query.size)
    )
    items = [
        ReportListItem(
            id=report.code,
            title=report.title,
            status=report.status,
            ai_status=report.ai_status,
            awaiting_info=report.awaiting_info,
            location=report.location_text,
            equipment=report.equipment_text,
            reporter=UserRef.model_validate(reporter),
            created_at=report.created_at,
        )
        for report, reporter in rows
    ]
    return Page(items=items, page=query.page, size=query.size, total=total or 0)


async def get_report_timeline(db: AsyncSession, code: str, user: User) -> TimelineResponse:
    """진행 타임라인. 볼 수 있는 사람은 제보 상세와 같다 (없으면 404, 권한 없으면 403)."""
    report = await get_viewable_report(db, code, user)
    return await list_events(db, report.id)


async def acknowledge_report(db: AsyncSession, code: str, user: User) -> ReportAcknowledgeResponse:
    """관리자 제보 확인: 미확인이면 검토 중으로 바꾸고 ACKNOWLEDGED 를 남긴다.

    상세 화면을 열 때마다 호출해도 되도록, 이미 확인된 제보는 바꾸지 않고 그대로 돌려준다.
    """
    report = await get_viewable_report(db, code, user)
    # 두 관리자가 동시에 열어도 이벤트가 한 번만 남도록 행을 잠그고 최신 상태를 다시 읽는다
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)
    if report.status == ReportStatus.UNREVIEWED:
        change_status(report, ReportStatus.REVIEWING)
        await add_event(db, report_id=report.id, type=EventType.ACKNOWLEDGED, actor_id=user.id)
        await db.commit()
    return ReportAcknowledgeResponse(
        id=report.code, status=report.status, acknowledged_at=report.acknowledged_at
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
    if user.site_id is None:  # 제보는 사업장 단위로 관리된다 (reports.site_id 필수)
        raise AppError(
            ErrorCode.FORBIDDEN, "소속 사업장이 없어 제보할 수 없습니다. 관리자에게 문의해 주세요."
        )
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

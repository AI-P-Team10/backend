from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_reports.models import AiReport, AiReportSource
from app.core.errors import AppError, ErrorCode
from app.files.models import File, FileKind
from app.files.service import file_url
from app.info_requests.models import InfoResponse
from app.reports.models import Report
from app.reports.schemas import (
    InfoResponseRef,
    LatestAiReport,
    PhotoRef,
    ReportDetailResponse,
    ReportTimes,
)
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

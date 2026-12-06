from datetime import date, datetime, time, timedelta

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.schemas import KST
from app.dashboard.schemas import (
    DashboardAttention,
    DashboardDailyItem,
    DashboardDailyResponse,
    DashboardRecentReport,
    DashboardStatusCounts,
    DashboardSummaryResponse,
)
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.reports.models import AiStatus, Report, ReportStatus
from app.users.models import User


def _submitted_reports(user: User) -> tuple[ColumnElement[bool], ...]:
    return (
        Report.site_id == user.site_id,
        Report.is_draft.is_(False),
        Report.submitted_at.is_not(None),
    )


async def get_summary(db: AsyncSession, user: User) -> DashboardSummaryResponse:
    conditions = _submitted_reports(user)
    has_info_request = (
        select(InfoRequest.id)
        .where(
            InfoRequest.report_id == Report.id,
            InfoRequest.status.in_((InfoRequestStatus.OPEN, InfoRequestStatus.ANSWERED)),
        )
        .exists()
    )
    totals = await db.execute(
        select(
            *(
                func.count().filter(Report.status == status).label(status.value)
                for status in ReportStatus
            ),
            func.count()
            .filter(
                Report.status == ReportStatus.UNREVIEWED, Report.ai_status == AiStatus.SUCCEEDED
            )
            .label("review_pending"),
            func.count().filter(has_info_request).label("info_check"),
        ).where(*conditions)
    )
    counts = totals.mappings().one()
    recent = await db.execute(
        select(
            Report.code.label("id"),
            Report.title,
            Report.location_text.label("location"),
            Report.status,
            Report.created_at,
        )
        .where(*conditions)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(5)
    )
    return DashboardSummaryResponse(
        counts=DashboardStatusCounts.model_validate(counts),
        recent=[DashboardRecentReport.model_validate(row) for row in recent.mappings()],
        needs_attention=DashboardAttention.model_validate(counts),
    )


def _today_kst() -> date:
    return datetime.now(KST).date()


async def get_daily(db: AsyncSession, user: User, days: int) -> DashboardDailyResponse:
    end = _today_kst() + timedelta(days=1)
    start = end - timedelta(days=days)
    report_date = cast(func.timezone("Asia/Seoul", Report.created_at), Date)
    rows = await db.execute(
        select(report_date, Report.status, func.count())
        .where(
            *_submitted_reports(user),
            Report.created_at >= datetime.combine(start, time.min, tzinfo=KST),
            Report.created_at < datetime.combine(end, time.min, tzinfo=KST),
        )
        .group_by(report_date, Report.status)
    )
    counts_by_day: dict[date, dict[str, int]] = {
        start + timedelta(days=offset): {} for offset in range(days)
    }
    for day, status, count in rows:
        counts_by_day[day][status.value] = count
    return DashboardDailyResponse(
        items=[
            DashboardDailyItem(
                date=day,
                total=sum(counts.values()),
                by_status=DashboardStatusCounts.model_validate(counts),
            )
            for day, counts in counts_by_day.items()
        ]
    )

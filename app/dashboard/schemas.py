from datetime import date

from app.core.schemas import KSTDatetime, Schema
from app.reports.models import ReportStatus


class DashboardStatusCounts(Schema):
    unreviewed: int = 0
    reviewing: int = 0
    in_progress: int = 0
    done: int = 0


class DashboardRecentReport(Schema):
    id: str
    title: str | None
    location: str
    status: ReportStatus
    created_at: KSTDatetime


class DashboardAttention(Schema):
    review_pending: int
    info_check: int


class DashboardSummaryResponse(Schema):
    counts: DashboardStatusCounts
    recent: list[DashboardRecentReport]
    needs_attention: DashboardAttention


class DashboardDailyItem(Schema):
    date: date
    total: int
    by_status: DashboardStatusCounts


class DashboardDailyResponse(Schema):
    items: list[DashboardDailyItem]

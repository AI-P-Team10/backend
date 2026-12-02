from app.ai_reports.models import AiReport
from app.core.schemas import KSTDatetime, Schema, UserRef
from app.reports.models import AiStatus, ReportStatus


class ReportTimes(Schema):
    submitted_at: KSTDatetime | None
    ai_generated_at: KSTDatetime | None
    acknowledged_at: KSTDatetime | None


class PhotoRef(Schema):
    id: int
    url: str


class LatestAiReport(Schema):
    version: int
    summary: str | None

    @classmethod
    def from_model(cls, ai_report: AiReport) -> "LatestAiReport":
        return cls(version=ai_report.version, summary=ai_report.content.get("report_summary"))


class InfoResponseRef(Schema):
    id: int
    created_at: KSTDatetime


class ReportDetailResponse(Schema):
    """GET /reports/{id} — 제보 상세 (W06, W08, A03)"""

    id: str  # 제보 코드 (R-001)
    title: str | None
    status: ReportStatus
    ai_status: AiStatus
    awaiting_info: bool
    location: str
    equipment: str | None
    reporter: UserRef
    assignee: UserRef | None
    times: ReportTimes
    photo: PhotoRef | None
    latest_ai_report: LatestAiReport | None
    info_responses: list[InfoResponseRef]

from typing import Annotated

from pydantic import Field, StringConstraints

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


# 앞뒤 공백을 지운 뒤 길이를 검사한다 (공백만 입력하면 400)
Text200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text2000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ReportCreate(Schema):
    """POST /reports — 제보 제출 (W05). 사진은 먼저 POST /files 로 올리고 id 만 보낸다."""

    file_ids: list[int] = Field(min_length=1, max_length=5, description="사진 id 1~5장, 순서대로")
    location: Text200 = Field(description="위치 (예: A동 / 생산 1구역)")
    equipment: Text200 | None = Field(default=None, description="설비명 (선택)")
    description: Text2000 = Field(description="상황 설명")


class ReportCreateResponse(Schema):
    id: str  # 제보 코드 (R-005)
    status: ReportStatus
    ai_status: AiStatus
    created_at: KSTDatetime

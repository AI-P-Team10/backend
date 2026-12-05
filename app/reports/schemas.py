from datetime import date
from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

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
    ai_error: str | None  # AI 보고서 생성 실패 이유 (failed 일 때만). 다시 생성하면 null
    awaiting_info: bool
    location: str
    equipment: str | None
    reporter: UserRef
    assignee: UserRef | None
    times: ReportTimes
    photo: PhotoRef | None
    latest_ai_report: LatestAiReport | None
    info_responses: list[InfoResponseRef]


class ReportSubmissionResponse(Schema):
    """GET /reports/{id}/submission — 작업자 제출 원본 (제출 보고서 모달). 제출 후 바뀌지 않는다."""

    report_id: str  # 제보 코드 (R-001)
    submitted_at: KSTDatetime | None
    reporter: UserRef
    photos: list[PhotoRef]  # 원본 사진, 제출 순서대로. 추가 제출 사진은 GET /info-responses/{id}
    location: str
    equipment: str | None
    description: str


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


class ReportAcknowledgeResponse(Schema):
    id: str  # 제보 코드 (R-003)
    status: ReportStatus
    acknowledged_at: KSTDatetime | None


class ReportListQuery(Schema):
    """GET /reports 쿼리. 모두 선택이고, 생략하면 전체."""

    status: ReportStatus | None = Field(default=None, description="처리 상태")
    q: str | None = Field(default=None, max_length=100, description="제목·위치·설비 검색")
    date_from: date | None = Field(default=None, alias="from", description="접수일 시작 (KST)")
    date_to: date | None = Field(default=None, alias="to", description="접수일 끝 (KST, 포함)")
    page: int = Field(default=1, ge=1)
    size: int = Field(default=10, ge=1, le=100)

    @model_validator(mode="after")
    def _check_range(self) -> "ReportListQuery":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("from 은 to 보다 늦을 수 없습니다.")
        return self


class ReportListItem(Schema):
    """GET /reports 목록 한 줄 (W07, A02)"""

    id: str  # 제보 코드 (R-001)
    title: str | None
    status: ReportStatus
    ai_status: AiStatus
    awaiting_info: bool
    location: str
    equipment: str | None
    reporter: UserRef
    created_at: KSTDatetime  # 접수 시각

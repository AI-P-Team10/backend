from typing import Annotated

from pydantic import ConfigDict, Field, StrictBool, StringConstraints, model_validator

from app.ai_reports.schemas import AiReportDetailResponse
from app.core.schemas import KSTDatetime, Schema, UserRef
from app.info_requests.schemas import InfoResponseDetail
from app.reports.models import ReportStatus
from app.reports.schemas import PhotoRef, ReportSubmissionResponse

DatabaseId = Annotated[int, Field(strict=True, gt=0, le=2**31 - 1)]
ActionText = Annotated[str, StringConstraints(strip_whitespace=True)]


class ActionUpdate(Schema):
    model_config = ConfigDict(extra="forbid")

    finding: ActionText | None = None
    action_taken: ActionText | None = None
    file_ids: list[DatabaseId]
    assignee_id: DatabaseId | None = None
    is_draft: StrictBool

    @model_validator(mode="after")
    def validate_completion(self) -> "ActionUpdate":
        if not self.is_draft:
            if not self.finding or not self.action_taken:
                raise ValueError("완료하려면 현장 확인 내용과 조치 내용을 입력해 주세요.")
            if self.assignee_id is None:
                raise ValueError("완료하려면 조치 담당자를 지정해 주세요.")
        return self


class ActionSaveResponse(Schema):
    id: int
    report_id: str
    status: ReportStatus
    is_draft: bool
    updated_at: KSTDatetime


class FinalActionResponse(Schema):
    finding: str | None
    action_taken: str | None
    photos: list[PhotoRef]
    recorded_by: UserRef | None


class FinalReportResponse(Schema):
    id: str
    title: str | None
    location: str
    equipment: str | None
    completed_at: KSTDatetime | None
    assignee: UserRef | None
    submission: ReportSubmissionResponse
    ai_report: AiReportDetailResponse | None
    info_responses: list[InfoResponseDetail]
    action: FinalActionResponse

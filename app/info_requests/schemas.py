from typing import Annotated

from pydantic import Field, StringConstraints, model_validator

from app.core.schemas import KSTDatetime, Schema, UserRef
from app.info_requests.models import InfoRequestStatus
from app.reports.schemas import PhotoRef

# 앞뒤 공백을 지운 뒤 길이를 검사한다 (공백만 입력하면 400)
Text1000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Text2000 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class InfoRequestCreate(Schema):
    """POST /reports/{id}/info-requests — 추가 정보 요청 (A04). 받는 사람은 제보자로 정해져 있다."""

    message: Text1000 = Field(description="작업자에게 보낼 요청 내용")


class InfoRequestCreateResponse(Schema):
    id: int
    report_id: str  # 제보 코드 (R-001)
    status: InfoRequestStatus
    created_at: KSTDatetime


class InfoRequestResponse(Schema):
    """GET /info-requests/{id} — 추가 정보 요청 (W09, 타임라인 ref.kind=info_request)"""

    id: int
    report_id: str  # 제보 코드 (R-001)
    message: str
    status: InfoRequestStatus  # open 답변 전 / answered 답변함 / closed 답변 없이 닫힘(조치 완료)
    requested_by: UserRef
    created_at: KSTDatetime
    answered_at: KSTDatetime | None
    response_id: int | None  # 답변했으면 추가 제출 id (GET /info-responses/{id})


class InfoResponseCreate(Schema):
    """POST /info-requests/{id}/responses — 추가 정보 보내기 (W09).
    사진은 먼저 POST /files 로 올린다.
    사진과 설명 중 하나는 있어야 한다."""

    file_ids: list[int] = Field(
        default_factory=list, max_length=5, description="사진 id 0~5장, 순서대로"
    )
    description: Text2000 | None = Field(default=None, description="설명 (선택)")

    @model_validator(mode="after")
    def _photo_or_description(self) -> "InfoResponseCreate":
        if not self.file_ids and self.description is None:
            raise ValueError("사진이나 설명 중 하나는 보내야 합니다.")
        return self


class InfoResponseCreateResponse(Schema):
    id: int
    info_request_id: int
    created_at: KSTDatetime


class InfoRequestRef(Schema):
    id: int
    message: str


class InfoResponseDetail(Schema):
    """GET /info-responses/{id} — 추가 제출 내용 모달 (타임라인 ref.kind=info_response)"""

    id: int
    report_id: str  # 제보 코드 (R-001)
    info_request: InfoRequestRef
    submitted_by: UserRef
    created_at: KSTDatetime
    photos: list[PhotoRef]  # 추가 제출 사진, 보낸 순서대로
    description: str | None

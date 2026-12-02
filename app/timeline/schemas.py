from app.core.schemas import KSTDatetime, Schema, UserRef
from app.timeline.models import EventType


class TimelineRef(Schema):
    """이벤트를 눌렀을 때 열 모달. kind 에 따라 id 또는 version 을 쓴다.

    | kind          | 쓰는 값  | 여는 화면 (API)                                   |
    | submission    | -        | 제출 보고서 (GET /reports/{id}/submission)       |
    | ai_report     | version  | AI 보고서 vN (GET /reports/{id}/ai-reports/{version}) |
    | info_request  | id       | 추가 정보 요청 (GET /info-requests/{id})          |
    | info_response | id       | 추가 제출 내용 (GET /info-responses/{id})         |
    | action        | id       | 조치 기록 (GET /reports/{id}/final-report)        |
    """

    kind: str
    id: int | None = None
    version: int | None = None


class TimelineItem(Schema):
    type: EventType
    at: KSTDatetime
    title: str
    detail: str | None
    actor: UserRef | None  # 시스템 이벤트(AI 보고서 생성 등)는 null
    ref: TimelineRef | None  # 열 모달이 없으면 null (제보 확인, 조치 완료 등)


class TimelineResponse(Schema):
    """GET /reports/{id}/timeline — 진행 타임라인 (W08, A03, A06). 오래된 순."""

    items: list[TimelineItem]

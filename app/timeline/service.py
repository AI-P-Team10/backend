"""타임라인 기록. timeline_events 는 반드시 add_event() 로만 쓴다."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.schemas import UserRef
from app.timeline.models import EventType, TimelineEvent
from app.timeline.schemas import TimelineItem, TimelineRef, TimelineResponse
from app.users.models import User

# 컬럼 길이 (models.TimelineEvent). 넘는 글은 잘라서 저장한다
_TITLE_MAX = TimelineEvent.__table__.c.title.type.length
_DETAIL_MAX = TimelineEvent.__table__.c.detail.type.length


def _clip(text: str | None, limit: int) -> str | None:
    """limit 를 넘으면 끝을 '…' 로 바꿔 limit 글자에 맞춘다."""
    if text is None or len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


# 화면 기본 문구 (API 명세서 '타임라인 이벤트' 표)
DEFAULT_TITLES: dict[EventType, str] = {
    EventType.SUBMITTED: "작업자 제보 보고서 제출",
    EventType.AI_REPORT_GENERATED: "AI 보고서 초안 생성",
    EventType.AI_REPORT_FAILED: "AI 보고서 생성 실패",
    EventType.ACKNOWLEDGED: "관리자 제보 확인",
    EventType.REPORT_REVISED: "보고서 수정",
    EventType.INFO_REQUESTED: "추가 정보 요청",
    EventType.INFO_SUBMITTED: "작업자가 추가 정보 제출",
    EventType.ACTION_RECORDED: "현장 확인·조치 기록",
    EventType.COMPLETED: "조치 완료",
}


async def add_event(
    db: AsyncSession,
    *,
    report_id: int,
    type: EventType,
    actor_id: int | None = None,
    title: str | None = None,
    detail: str | None = None,
    ref_kind: str | None = None,
    ref_id: int | None = None,
) -> TimelineEvent:
    """타임라인 이벤트를 추가한다. commit 은 호출한 쪽에서 한다.

    title·detail 이 컬럼 길이(200·500자)를 넘으면 잘라서 저장한다.
    전체 글은 ref 로 연 화면에서 본다.
    ref_kind/ref_id 는 화면에서 모달을 열 때 쓴다.
    예) ref_kind="ai_report", ref_id=<버전>, ref_kind="info_request", ref_id=<요청 id>
    """
    event = TimelineEvent(
        report_id=report_id,
        type=type,
        actor_id=actor_id,
        title=_clip(title or DEFAULT_TITLES[type], _TITLE_MAX),
        detail=_clip(detail, _DETAIL_MAX),
        ref_kind=ref_kind,
        ref_id=ref_id,
    )
    db.add(event)
    await db.flush()
    return event


def _ref(event: TimelineEvent) -> TimelineRef | None:
    """DB 의 ref_kind/ref_id 를 응답 ref 로 바꾼다. AI 보고서는 ref_id 에 버전 번호가 들어 있다."""
    if event.ref_kind is None:
        return None
    if event.ref_kind == "ai_report":
        return TimelineRef(kind=event.ref_kind, version=event.ref_id)
    return TimelineRef(kind=event.ref_kind, id=event.ref_id)


async def list_events(db: AsyncSession, report_id: int) -> TimelineResponse:
    """제보의 타임라인을 오래된 순으로 돌려준다. 권한 검사는 호출한 쪽(reports)에서 한다."""
    rows = await db.execute(
        select(TimelineEvent, User)
        .outerjoin(User, User.id == TimelineEvent.actor_id)
        .where(TimelineEvent.report_id == report_id)
        .order_by(TimelineEvent.created_at, TimelineEvent.id)
    )
    return TimelineResponse(
        items=[
            TimelineItem(
                type=event.type,
                at=event.created_at,
                title=event.title,
                detail=event.detail,
                actor=UserRef.model_validate(actor) if actor else None,
                ref=_ref(event),
            )
            for event, actor in rows
        ]
    )

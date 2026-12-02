"""타임라인 기록. timeline_events 는 반드시 add_event() 로만 쓴다."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.timeline.models import EventType, TimelineEvent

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

    ref_kind/ref_id 는 화면에서 모달을 열 때 쓴다.
    예) ref_kind="ai_report", ref_id=<버전>, ref_kind="info_request", ref_id=<요청 id>
    """
    event = TimelineEvent(
        report_id=report_id,
        type=type,
        actor_id=actor_id,
        title=title or DEFAULT_TITLES[type],
        detail=detail,
        ref_kind=ref_kind,
        ref_id=ref_id,
    )
    db.add(event)
    await db.flush()
    return event

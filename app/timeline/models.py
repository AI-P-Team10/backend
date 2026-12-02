from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_column, str_enum


class EventType(StrEnum):
    SUBMITTED = "SUBMITTED"
    AI_REPORT_GENERATED = "AI_REPORT_GENERATED"
    AI_REPORT_FAILED = "AI_REPORT_FAILED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    REPORT_REVISED = "REPORT_REVISED"
    INFO_REQUESTED = "INFO_REQUESTED"
    INFO_SUBMITTED = "INFO_SUBMITTED"
    ACTION_RECORDED = "ACTION_RECORDED"
    COMPLETED = "COMPLETED"


class TimelineEvent(Base):
    """제보 타임라인. 직접 생성하지 말고 add_event() 로만 기록한다."""

    __tablename__ = "timeline_events"
    __table_args__ = (Index("ix_timeline_events_report_id_created_at", "report_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"))
    type: Mapped[EventType] = mapped_column(str_enum(EventType, "event_type"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str | None] = mapped_column(String(500))
    ref_kind: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[int | None]
    created_at: Mapped[datetime] = created_at_column()

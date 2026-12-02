from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_column, str_enum


class ReportStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    REVIEWING = "reviewing"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class AiStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        Index("ix_reports_site_id_status", "site_id", "status"),
        Index("ix_reports_reporter_id_created_at", "reporter_id", "created_at"),
        Index("ix_reports_submitted_at", "submitted_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, comment="R-001")
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    location_id: Mapped[int | None] = mapped_column(ForeignKey("locations.id"))
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    location_text: Mapped[str] = mapped_column(String(200))
    equipment_text: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(String(200))
    # status 는 직접 대입하지 말고 반드시 change_status() 로 변경한다
    status: Mapped[ReportStatus] = mapped_column(
        str_enum(ReportStatus, "report_status"), server_default=ReportStatus.UNREVIEWED.value
    )
    ai_status: Mapped[AiStatus] = mapped_column(
        str_enum(AiStatus, "ai_status"), server_default=AiStatus.PENDING.value
    )
    ai_error: Mapped[str | None] = mapped_column(Text)
    awaiting_info: Mapped[bool] = mapped_column(Boolean, server_default=false())
    is_draft: Mapped[bool] = mapped_column(Boolean, server_default=false())
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), onupdate=func.now()
    )

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_column, str_enum


class AiReportSource(StrEnum):
    AI = "ai"
    MANAGER_EDIT = "manager_edit"


class AiReport(Base):
    """AI 보고서 버전. 수정·재생성 시 덮어쓰지 않고 새 버전 행을 추가한다."""

    __tablename__ = "ai_reports"
    __table_args__ = (UniqueConstraint("report_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"))
    version: Mapped[int]
    source: Mapped[AiReportSource] = mapped_column(str_enum(AiReportSource, "ai_report_source"))
    based_on_version: Mapped[int | None]
    model: Mapped[str | None] = mapped_column(String(100))
    # 보고서 양식 확정 전까지 JSON (title, report_summary, observation, check_items ...)
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = created_at_column()

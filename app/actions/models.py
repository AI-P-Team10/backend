from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Action(Base):
    """현장 확인·조치 기록. 제보당 1건(1:1), 임시 저장 시 같은 행을 갱신한다."""

    __tablename__ = "actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), unique=True)
    finding: Mapped[str | None] = mapped_column(Text)
    action_taken: Mapped[str | None] = mapped_column(Text)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    is_draft: Mapped[bool] = mapped_column(Boolean, server_default=true())
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

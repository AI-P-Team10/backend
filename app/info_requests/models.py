from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_column, str_enum


class InfoRequestStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    CLOSED = "closed"  # 답변 없이 닫힘 (조치 완료)


class InfoRequest(Base):
    __tablename__ = "info_requests"
    # 제보의 답변 안 된 요청 확인 (요청 보내기): report_id + status 조건
    __table_args__ = (Index("ix_info_requests_report_id_status", "report_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    target_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[InfoRequestStatus] = mapped_column(
        str_enum(InfoRequestStatus, "info_request_status"),
        server_default=InfoRequestStatus.OPEN.value,
    )
    created_at: Mapped[datetime] = created_at_column()
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InfoResponse(Base):
    __tablename__ = "info_responses"
    # 제보의 추가 제출 목록 (AI 다시 생성 입력): report_id 조건, created_at·id 정렬
    __table_args__ = (
        Index("ix_info_responses_report_id_created_at", "report_id", "created_at", "id"),
        # 요청에 달린 답변 찾기 (요청 보기의 response_id)
        Index("ix_info_responses_request_id", "request_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("info_requests.id"))
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"))
    responder_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at_column()

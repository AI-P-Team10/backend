from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at_column, str_enum


class FileKind(StrEnum):
    ORIGINAL = "original"
    ADDITIONAL = "additional"
    ACTION = "action"


class File(Base):
    """업로드 파일. POST /files 로 먼저 올리고, 이후 제보·추가 제출·조치 저장 시
    report_id / info_response_id / action_id 중 하나를 채운다."""

    __tablename__ = "files"
    __table_args__ = (
        # 제보 원본 사진 (대표 사진, AI 생성 입력): report_id + kind 조건, sort_order·id 정렬
        Index("ix_files_report_id_kind", "report_id", "kind", "sort_order", "id"),
        # 추가 제출 사진 (AI 다시 생성 입력)
        Index("ix_files_info_response_id", "info_response_id", "sort_order", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[FileKind | None] = mapped_column(str_enum(FileKind, "file_kind"))
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id"))
    info_response_id: Mapped[int | None] = mapped_column(ForeignKey("info_responses.id"))
    action_id: Mapped[int | None] = mapped_column(ForeignKey("actions.id"))
    path: Mapped[str] = mapped_column(String(500))
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int]
    sort_order: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = created_at_column()

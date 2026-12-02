"""공통 응답 스키마 도구."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, PlainSerializer

KST = timezone(timedelta(hours=9))


def _to_kst(value: datetime) -> str:
    return value.astimezone(KST).isoformat()


# 응답 시간은 KST ISO 8601 로 내려간다 (예: 2026-11-30T10:20:00+09:00)
KSTDatetime = Annotated[datetime, PlainSerializer(_to_kst, return_type=str)]


class Schema(BaseModel):
    """응답/요청 스키마 베이스. ORM 객체에서 바로 변환할 수 있다."""

    model_config = ConfigDict(from_attributes=True)


class UserRef(Schema):
    """다른 리소스에 붙는 사용자 요약 ({ id, name })."""

    id: int
    name: str


T = TypeVar("T")


class Page(Schema, Generic[T]):
    """목록 응답 공통 형식: { items, page, size, total }. 예) Page[ReportListItem]

    total 은 필터를 적용한 전체 개수다. 화면의 "전체 12건", "1/3" 페이지 표시에 쓴다.
    """

    items: list[T]
    page: int
    size: int
    total: int

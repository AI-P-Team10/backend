"""공통 응답 스키마 도구."""

from datetime import datetime, timedelta, timezone
from typing import Annotated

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

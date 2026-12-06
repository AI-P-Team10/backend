"""추가 정보 요청·답변 조회 함수 (다른 도메인이 쓰는 읽기 전용).

reports.service(제보 상세)와 ai_reports.service(생성 입력)가 부른다.
info_requests.service 는 reports.service 를 import 하므로, 순환 import 를 피하려고
모델만 import 하는 조회 모듈로 나눈다.
"""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.info_requests.models import InfoRequest, InfoResponse


async def list_report_responses(db: AsyncSession, report_id: int) -> Sequence[InfoResponse]:
    """제보에 온 추가 제출(답변) 전체, 오래된 순."""
    rows = await db.scalars(
        select(InfoResponse)
        .where(InfoResponse.report_id == report_id)
        .order_by(InfoResponse.created_at, InfoResponse.id)
    )
    return rows.all()


async def list_report_responses_with_request(
    db: AsyncSession, report_id: int
) -> list[tuple[InfoResponse, str]]:
    """추가 제출과 그 요청 메시지 (AI 다시 생성 입력), 오래된 순."""
    rows = await db.execute(
        select(InfoResponse, InfoRequest.message)
        .join(InfoRequest, InfoRequest.id == InfoResponse.request_id)
        .where(InfoResponse.report_id == report_id)
        .order_by(InfoResponse.created_at, InfoResponse.id)
    )
    return [(response, message) for response, message in rows.all()]

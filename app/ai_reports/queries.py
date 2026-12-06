"""AI 보고서 조회 함수 (다른 도메인이 쓰는 읽기 전용).

reports.service 가 제보 상세를 만들 때 부른다. ai_reports.service 는 reports.service 를
import 하므로, 여기 함수를 service 에 두면 순환 import 가 된다. 그래서 모델만 import 하는
조회 모듈로 나눈다 (가벼운 CQRS: 조회는 queries, 변경은 service).
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_reports.models import AiReport, AiReportSource


async def get_latest_ai_report(db: AsyncSession, report_id: int) -> AiReport | None:
    """최신 버전 (AI 생성이든 관리자 수정이든 번호가 가장 큰 것)."""
    return await db.scalar(
        select(AiReport)
        .where(AiReport.report_id == report_id)
        .order_by(AiReport.version.desc())
        .limit(1)
    )


async def get_last_ai_generated_at(db: AsyncSession, report_id: int) -> datetime | None:
    """AI 가 마지막으로 생성한 시각 (관리자 수정본은 제외)."""
    return await db.scalar(
        select(func.max(AiReport.created_at)).where(
            AiReport.report_id == report_id, AiReport.source == AiReportSource.AI
        )
    )

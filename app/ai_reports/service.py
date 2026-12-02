"""AI 보고서 생성 (백그라운드).

흐름
  POST /reports 응답 → BackgroundTasks 로 generate_ai_report(report_id) 실행
    1. 입력 읽기     제보 위치·설비·설명 + 원본 사진 (세션을 짧게 쓰고 닫는다)
    2. VLM 호출      약 45초. 이 동안 DB 연결을 붙잡지 않는다
    3. 결과 저장     성공: ai_reports 새 버전, 제보 제목 갱신, succeeded, AI_REPORT_GENERATED
                    실패: failed, ai_error, AI_REPORT_FAILED
  서버가 재시작되면 BackgroundTasks 가 사라지므로, 시작 시 pending 제보를 다시 생성한다 (main.py).

VLM 은 메모리를 많이 써서(16GB 기준) 한 번에 한 건씩만 생성한다 (_lock).
"""

import asyncio
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai_reports.generator import GenerationError, ReportGenerator, ReportInput
from app.ai_reports.models import AiReport, AiReportSource
from app.files.models import File, FileKind
from app.files.storage import Storage
from app.reports.models import AiStatus, Report
from app.timeline.models import EventType
from app.timeline.service import add_event

logger = logging.getLogger(__name__)

_lock: asyncio.Lock | None = None


def _generation_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


async def generate_ai_report(
    report_id: int,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    generator: ReportGenerator,
    storage: Storage,
) -> None:
    async with _generation_lock():
        # 1. 입력 읽기
        async with session_factory() as db:
            report = await db.get(Report, report_id)
            if report is None or report.ai_status != AiStatus.PENDING:
                return  # 이미 처리됐거나 없는 제보
            photos = (
                await db.scalars(
                    select(File)
                    .where(File.report_id == report_id, File.kind == FileKind.ORIGINAL)
                    .order_by(File.sort_order, File.id)
                )
            ).all()
            paths = [p.path for p in photos]
            data = ReportInput(
                images=[],
                location=report.location_text,
                equipment=report.equipment_text,
                description=report.description,
            )

        # 2. VLM 호출
        try:
            for path in paths:
                image = await storage.read(path)
                if image is None:
                    raise GenerationError(f"사진 파일이 없습니다: {path}")
                data.images.append(image)
            if not data.images:
                raise GenerationError("첨부된 사진이 없습니다.")
            content = await generator.generate(data)
            error = None
        except GenerationError as e:
            content, error = None, str(e)
        except Exception:
            logger.exception("AI 보고서 생성 중 예상치 못한 오류 (report_id=%s)", report_id)
            content, error = None, "AI 보고서 생성 중 오류가 발생했습니다."

        # 3. 결과 저장
        async with session_factory() as db:
            report = await db.get(Report, report_id)
            if report is None:
                return
            if content is None:
                report.ai_status = AiStatus.FAILED
                report.ai_error = error
                await add_event(
                    db, report_id=report_id, type=EventType.AI_REPORT_FAILED, detail=error
                )
                logger.warning("AI 보고서 생성 실패 (report_id=%s): %s", report_id, error)
            else:
                last = await db.scalar(
                    select(func.max(AiReport.version)).where(AiReport.report_id == report_id)
                )
                version = (last or 0) + 1
                db.add(
                    AiReport(
                        report_id=report_id,
                        version=version,
                        source=AiReportSource.AI,
                        model=generator.model_name,
                        content=content.model_dump(mode="json"),
                    )
                )
                report.title = content.title
                report.ai_status = AiStatus.SUCCEEDED
                report.ai_error = None
                await add_event(
                    db,
                    report_id=report_id,
                    type=EventType.AI_REPORT_GENERATED,
                    ref_kind="ai_report",
                    ref_id=version,
                )
            await db.commit()


async def pending_report_ids(db: AsyncSession) -> list[int]:
    """재시작 시 다시 생성할 제보 (제출 순)."""
    rows = await db.scalars(
        select(Report.id).where(Report.ai_status == AiStatus.PENDING).order_by(Report.id)
    )
    return list(rows)

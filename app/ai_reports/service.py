"""AI 보고서: 생성(백그라운드)과 조회.

생성 흐름
  POST /reports 응답 → BackgroundTasks 로 generate_ai_report(report_id) 실행
    1. 입력 읽기     제보 위치·설비·설명 + 원본 사진 (세션을 짧게 쓰고 닫는다)
                    추가 제출(요청·답변·추가 사진)이 있으면 함께 (다시 생성할 때)
    2. VLM 호출      약 45초. 이 동안 DB 연결을 붙잡지 않는다
    3. 결과 저장     성공: ai_reports 새 버전, 제보 제목 갱신, succeeded, AI_REPORT_GENERATED
                    실패: failed, ai_error, AI_REPORT_FAILED
    어느 단계에서 예외가 나도 failed 로 기록한다 (pending 에 멈추지 않게)
  서버가 재시작되면 BackgroundTasks 가 사라지므로, 시작 시 pending 제보를 다시 생성한다 (main.py).

VLM 은 메모리를 많이 써서(16GB 기준) 한 번에 한 건씩만 생성한다 (_lock).
그래서 한 건의 생성 시간에 상한을 둔다 (settings.ai_total_timeout, 넘으면 failed).

조회·수정 (API)
  GET  /reports/{id}/ai-reports                       버전 목록 (관리자)
  GET  /reports/{id}/ai-reports/{version}             특정 버전 본문 (제보를 볼 수 있는 사람)
  POST /reports/{id}/ai-reports/{version}/revisions   관리자 수정 → 새 버전 (관리자)
  POST /reports/{id}/ai-reports/regenerate            다시 생성 → pending 후 위 생성 흐름 (관리자)

버전 번호는 항상 제보 행을 FOR UPDATE 로 잠근 뒤 _next_version() 으로 정한다
(AI 생성과 관리자 수정이 동시에 저장돼도 번호가 겹치지 않게).
"""

import asyncio
import logging
import time

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai_reports.generator import (
    AdditionalInfo,
    GenerationError,
    ReportGenerator,
    ReportInput,
)
from app.ai_reports.models import AiReport, AiReportSource
from app.ai_reports.schemas import (
    AiReportContent,
    AiReportDetailResponse,
    AiReportRevisionCreate,
    AiReportVersionItem,
    AiReportVersionList,
)
from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.schemas import UserRef
from app.files.service import (
    file_url,
    get_info_responses_photos,
    get_report_cover_photo,
    get_report_original_photos,
)
from app.files.storage import Storage
from app.info_requests.queries import list_report_responses_with_request
from app.reports.models import AiStatus, Report, ReportStatus
from app.reports.schemas import PhotoRef
from app.reports.service import get_viewable_report
from app.timeline.models import EventType
from app.timeline.service import add_event
from app.users.models import User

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
    """어느 단계에서 실패해도 제보가 pending 으로 남지 않게 한다 (화면이 '생성 중'에 멈추지 않도록).
    - 2단계(VLM) 실패: GenerationError 메시지를 그대로 ai_error 에 남긴다
    - 1·3단계(DB) 실패: 새 세션으로 failed 를 기록한다. 이것도 실패하면 로그만 남기고,
      제보는 pending 이라 서버 재시작 시 다시 생성된다
    """
    async with _generation_lock():
        try:
            data, paths = await _read_input(report_id, session_factory)
        except Exception:
            logger.exception("AI 보고서 입력 읽기 실패 (report_id=%s)", report_id)
            await _mark_failed(report_id, session_factory, "AI 보고서 입력을 읽지 못했습니다.")
            return
        if data is None:
            return  # 이미 처리됐거나 없는 제보

        # 2. VLM 호출
        started = time.monotonic()
        try:
            for path in paths:
                image = await storage.read(path)
                if image is None:
                    raise GenerationError(f"사진 파일이 없습니다: {path}")
                data.images.append(image)
            if not data.images:
                raise GenerationError("첨부된 사진이 없습니다.")
            # 한 건이 lock 을 오래 잡지 않게 전체 시간에 상한을 둔다
            limit = settings.ai_total_timeout
            logger.info(
                "AI 보고서 생성 시작 (report_id=%s, 모델 %s, 사진 %d장)",
                report_id,
                generator.model_name,
                len(data.images),
            )
            try:
                async with asyncio.timeout(limit):
                    content = await generator.generate(data)
            except TimeoutError:
                raise GenerationError(f"AI 보고서 생성 시간 초과 ({limit}초)") from None
        except GenerationError as e:
            await _mark_failed(report_id, session_factory, str(e), started)
            return
        except Exception:
            logger.exception("AI 보고서 생성 중 예상치 못한 오류 (report_id=%s)", report_id)
            await _mark_failed(
                report_id, session_factory, "AI 보고서 생성 중 오류가 발생했습니다.", started
            )
            return

        # 3. 결과 저장
        try:
            await _save_result(report_id, session_factory, content, generator.model_name)
            logger.info(
                "AI 보고서 생성 완료 (report_id=%s, %.1f초)", report_id, time.monotonic() - started
            )
        except Exception:
            logger.exception("AI 보고서 저장 실패 (report_id=%s)", report_id)
            await _mark_failed(report_id, session_factory, "AI 보고서를 저장하지 못했습니다.")


# VLM 에 한 번에 보내는 사진 수 상한 (메모리).
# 원본 사진(최대 5장)을 먼저, 남는 만큼 추가 사진을 넣는다
MAX_IMAGES = 8


async def _read_input(
    report_id: int, session_factory: async_sessionmaker[AsyncSession]
) -> tuple[ReportInput | None, list[str]]:
    """1. 입력 읽기. 세션을 짧게 쓰고 닫는다 (VLM 호출 동안 DB 연결을 붙잡지 않음).
    추가 제출(관리자 요청 → 작업자 답변)이 있으면 답변 설명과 추가 사진도 넣는다."""
    async with session_factory() as db:
        report = await db.get(Report, report_id)
        if report is None or report.ai_status != AiStatus.PENDING:
            return None, []
        photos = await get_report_original_photos(db, report_id)
        responses = await list_report_responses_with_request(db, report_id)
        extra_photos = await get_info_responses_photos(db, [r.id for r, _ in responses])

        # 원본 사진을 먼저 넣고 남는 자리만큼 추가 사진을 넣는다 (오래된 답변부터).
        # 답변마다 실제로 보낸 수와 빠진 수를 따로 적어서 프롬프트의 사진 번호가 맞게 한다
        paths = [p.path for p in photos[:MAX_IMAGES]]
        additional = []
        for response, message in responses:
            mine = [f for f in extra_photos if f.info_response_id == response.id]
            sent = mine[: MAX_IMAGES - len(paths)]
            paths += [f.path for f in sent]
            additional.append(
                AdditionalInfo(
                    request=message,
                    response=response.description,
                    photo_count=len(sent),
                    photo_omitted=len(mine) - len(sent),
                )
            )
        data = ReportInput(
            images=[],
            location=report.location_text,
            equipment=report.equipment_text,
            description=report.description,
            additional=additional,
        )
        return data, paths


async def _save_result(
    report_id: int,
    session_factory: async_sessionmaker[AsyncSession],
    content: AiReportContent,
    model_name: str,
) -> None:
    """3. 성공 결과 저장: ai_reports 새 버전, 제보 제목 갱신, succeeded, AI_REPORT_GENERATED.

    다시 생성하는 동안 조치가 완료(done)됐으면 결과를 버리고 완료 당시 버전을 그대로 둔다
    (완료 보고서가 완료 뒤에 바뀌지 않게). 첫 생성은 버리면 AI 보고서가 영영 없으므로 저장한다.
    """
    async with session_factory() as db:
        try:
            # populate_existing: 생성하는 동안 바뀐 상태(조치 완료 등)를 다시 읽는다
            report = await db.get(Report, report_id, with_for_update=True, populate_existing=True)
            if report is None:
                return
            version = await _next_version(db, report_id)
            if report.status == ReportStatus.DONE and version > 1:
                logger.info("조치가 완료된 제보라 다시 생성 결과를 버림 (report_id=%s)", report_id)
                report.ai_status = AiStatus.SUCCEEDED
                report.ai_error = None
                await db.commit()
                return
            db.add(
                AiReport(
                    report_id=report_id,
                    version=version,
                    source=AiReportSource.AI,
                    model=model_name,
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
                # 첫 생성이 아니면 관리자가 다시 생성한 것이다
                title="AI 보고서 다시 생성" if version > 1 else None,
                ref_kind="ai_report",
                ref_id=version,
            )
            await db.commit()
        except Exception:
            await db.rollback()
            raise


async def _next_version(db: AsyncSession, report_id: int) -> int:
    """다음 버전 번호 = max(version) + 1. 호출 전에 제보 행을 FOR UPDATE 로 잠가야 한다.
    잠그지 않으면 두 저장이 같은 번호를 골라 unique 제약 위반이 난다."""
    last = await db.scalar(
        select(func.max(AiReport.version)).where(AiReport.report_id == report_id)
    )
    return (last or 0) + 1


async def _mark_failed(
    report_id: int,
    session_factory: async_sessionmaker[AsyncSession],
    error: str,
    started: float | None = None,
) -> None:
    """실패 기록: failed, ai_error, AI_REPORT_FAILED. 기록도 실패하면 로그만 남긴다."""
    elapsed = f", {time.monotonic() - started:.1f}초" if started is not None else ""
    logger.warning("AI 보고서 생성 실패 (report_id=%s%s): %s", report_id, elapsed, error)
    try:
        async with session_factory() as db:
            report = await db.get(Report, report_id, with_for_update=True)
            if report is None or report.ai_status != AiStatus.PENDING:
                return
            report.ai_status = AiStatus.FAILED
            report.ai_error = error
            await add_event(
                db, report_id=report_id, type=EventType.AI_REPORT_FAILED, detail=error[:500]
            )
            await db.commit()
    except Exception:
        logger.exception("AI 보고서 실패 기록도 실패 (report_id=%s)", report_id)


async def pending_report_ids(db: AsyncSession) -> list[int]:
    """재시작 시 다시 생성할 제보 (제출 순)."""
    rows = await db.scalars(
        select(Report.id).where(Report.ai_status == AiStatus.PENDING).order_by(Report.id)
    )
    return list(rows)


# ── 조회 API ────────────────────────────────────────────────


async def list_versions(db: AsyncSession, code: str, user: User) -> AiReportVersionList:
    """버전 목록 (A04 수정 이력). 오래된 순. 생성 전이거나 실패한 제보는 빈 목록이다.
    볼 수 있는 범위는 제보 상세와 같다 (관리자만 호출하는 것은 router 가 막는다)."""
    report = await get_viewable_report(db, code, user)
    rows = await db.execute(
        select(AiReport, User)
        .outerjoin(User, User.id == AiReport.created_by)
        .where(AiReport.report_id == report.id)
        .order_by(AiReport.version)
    )
    return AiReportVersionList(
        items=[
            AiReportVersionItem(
                version=ai_report.version,
                source=ai_report.source,
                based_on_version=ai_report.based_on_version,
                model=ai_report.model,
                created_by=UserRef.model_validate(creator) if creator else None,
                created_at=ai_report.created_at,
            )
            for ai_report, creator in rows
        ]
    )


async def get_version(
    db: AsyncSession, code: str, version: int, user: User
) -> AiReportDetailResponse:
    """특정 버전 본문. 권한은 제보 상세와 같다 (작업자 본인 제보, 관리자 같은 사업장).
    없는 버전이면 404. 본문은 AiReportContent 로 다시 검증해 risk.level 을 계산해 내려준다."""
    report = await get_viewable_report(db, code, user)
    row = (
        await db.execute(
            select(AiReport, User)
            .outerjoin(User, User.id == AiReport.created_by)
            .where(AiReport.report_id == report.id, AiReport.version == version)
        )
    ).first()
    if row is None:
        raise AppError(ErrorCode.NOT_FOUND, f"AI 보고서를 찾을 수 없습니다 (v{version}).")
    ai_report, creator = row
    photo = await get_report_cover_photo(db, report.id)
    return AiReportDetailResponse(
        report_id=report.code,
        version=ai_report.version,
        source=ai_report.source,
        based_on_version=ai_report.based_on_version,
        model=ai_report.model,
        created_by=UserRef.model_validate(creator) if creator else None,
        created_at=ai_report.created_at,
        photo=PhotoRef(id=photo.id, url=file_url(photo.id)) if photo else None,
        content=AiReportContent.model_validate(ai_report.content),
    )


# ── 수정 API ────────────────────────────────────────────────


async def create_revision(
    db: AsyncSession, code: str, version: int, data: AiReportRevisionCreate, user: User
) -> AiReportVersionItem:
    """관리자 수정 저장 (A04). 기존 버전은 그대로 두고 새 버전(manager_edit)을 만든다.
    1. 같은 사업장 제보인지 확인하고 제보 행을 잠근다 (버전 번호, 상태 확인을 최신 값으로)
    2. 고친 기준 버전이 없으면 404, 완료된 제보·AI 다시 생성 중이면 409
    3. 새 버전 저장 + 제보 제목을 수정본 제목으로 + REPORT_REVISED (ref: 새 버전)
    본문은 요청 검증(AiReportContent)을 통과한 값이고, risk.level 은 서버가 계산해 저장한다."""
    report = await get_viewable_report(db, code, user)
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)

    base = await db.scalar(
        select(AiReport.id).where(AiReport.report_id == report.id, AiReport.version == version)
    )
    if base is None:
        raise AppError(ErrorCode.NOT_FOUND, f"AI 보고서를 찾을 수 없습니다 (v{version}).")
    if report.status == ReportStatus.DONE:
        raise AppError(ErrorCode.INVALID_STATE, "조치가 완료된 제보는 보고서를 수정할 수 없습니다.")
    if report.ai_status == AiStatus.PENDING:
        raise AppError(
            ErrorCode.INVALID_STATE, "AI 보고서를 다시 생성하는 중이라 수정할 수 없습니다."
        )

    new_version = await _next_version(db, report.id)
    ai_report = AiReport(
        report_id=report.id,
        version=new_version,
        source=AiReportSource.MANAGER_EDIT,
        based_on_version=version,
        content=data.content.model_dump(mode="json"),
        created_by=user.id,
    )
    db.add(ai_report)
    report.title = data.content.title
    await add_event(
        db,
        report_id=report.id,
        type=EventType.REPORT_REVISED,
        actor_id=user.id,
        ref_kind="ai_report",
        ref_id=new_version,
    )
    await db.commit()
    await db.refresh(ai_report, ["created_at"])  # DB 기본값이라 저장 후 다시 읽는다
    return AiReportVersionItem(
        version=ai_report.version,
        source=ai_report.source,
        based_on_version=ai_report.based_on_version,
        model=None,
        created_by=UserRef.model_validate(user),
        created_at=ai_report.created_at,
    )


async def start_regeneration(db: AsyncSession, code: str, user: User) -> Report:
    """다시 생성 시작 (A04). ai_status 를 pending 으로 바꾸고 commit 한다.
    실제 생성은 router 가 백그라운드로 generate_ai_report 를 부른다 (제보 제출과 같은 흐름).
    기존 버전은 그대로 두고, 성공하면 다음 번호의 AI 버전이 생긴다.
    이미 생성 중이거나 완료된 제보면 409."""
    report = await get_viewable_report(db, code, user)
    # 두 관리자가 동시에 눌러도 한 번만 시작되도록 잠그고 최신 상태를 다시 읽는다
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)
    if report.ai_status == AiStatus.PENDING:
        raise AppError(ErrorCode.INVALID_STATE, "AI 보고서를 이미 생성하는 중입니다.")
    if report.status == ReportStatus.DONE:
        raise AppError(
            ErrorCode.INVALID_STATE, "조치가 완료된 제보는 보고서를 다시 생성할 수 없습니다."
        )
    report.ai_status = AiStatus.PENDING
    report.ai_error = None
    await db.commit()
    return report

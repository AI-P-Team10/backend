from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.actions.models import Action
from app.actions.schemas import (
    ActionSaveResponse,
    ActionUpdate,
    FinalActionResponse,
    FinalReportResponse,
)
from app.ai_reports.queries import get_latest_ai_report
from app.ai_reports.service import get_version
from app.core.errors import AppError, ErrorCode
from app.files.models import File
from app.files.service import attach_files, file_url, get_attachable_files
from app.info_requests.service import close_open_requests, list_response_details
from app.reports.models import Report, ReportStatus
from app.reports.schemas import PhotoRef
from app.reports.service import build_report_submission, ensure_can_view, get_viewable_report
from app.reports.status import change_status
from app.timeline.models import EventType
from app.timeline.service import add_event
from app.users.models import User, UserRole


async def _action_files(db: AsyncSession, action_id: int) -> list[File]:
    return list(
        await db.scalars(
            select(File).where(File.action_id == action_id).order_by(File.sort_order, File.id)
        )
    )


async def _validate_assignee(db: AsyncSession, report: Report, assignee_id: int | None) -> None:
    if assignee_id is None:
        return
    assignee = await db.get(User, assignee_id)
    if assignee is None or assignee.site_id != report.site_id or assignee.role != UserRole.MANAGER:
        raise AppError(ErrorCode.VALIDATION_ERROR, "같은 사업장의 관리자를 담당자로 지정해 주세요.")


def _saved_action(report: Report, action: Action) -> ActionSaveResponse:
    return ActionSaveResponse(
        id=action.id,
        report_id=report.code,
        status=report.status,
        is_draft=action.is_draft,
        updated_at=action.updated_at,
    )


async def save_action(
    db: AsyncSession, code: str, user: User, data: ActionUpdate
) -> ActionSaveResponse:
    report = await get_viewable_report(db, code, user)
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)
    if report is None:
        raise AppError(ErrorCode.NOT_FOUND, "제보를 찾을 수 없습니다.")
    ensure_can_view(report, user)
    if report.status == ReportStatus.DONE:
        raise AppError(ErrorCode.INVALID_STATE, "완료된 제보의 조치는 수정할 수 없습니다.")

    await _validate_assignee(db, report, data.assignee_id)
    action = await db.scalar(select(Action).where(Action.report_id == report.id))
    existing = await _action_files(db, action.id) if action else []
    current_files = {file.id: file for file in existing}
    ids = list(dict.fromkeys(data.file_ids))
    if (
        data.is_draft
        and action is not None
        and action.is_draft
        and report.status == ReportStatus.IN_PROGRESS
        and action.finding == data.finding
        and action.action_taken == data.action_taken
        and action.assignee_id == report.assignee_id == data.assignee_id
        and ids == list(current_files)
    ):
        return _saved_action(report, action)

    new_ids = [file_id for file_id in ids if file_id not in current_files]
    uploaded = await get_attachable_files(db, user, new_ids) if new_ids else []
    available = current_files | {file.id: file for file in uploaded}
    if action is None:
        action = Action(report_id=report.id)
        db.add(action)

    action.finding = data.finding
    action.action_taken = data.action_taken
    action.assignee_id = report.assignee_id = data.assignee_id
    action.is_draft = data.is_draft
    action.updated_by = user.id
    action.updated_at = datetime.now(UTC)
    await db.flush()

    requested = set(ids)
    for file in existing:
        if file.id not in requested:
            file.action_id = None
            file.kind = None
            file.sort_order = 0
    attach_files([available[file_id] for file_id in ids], action_id=action.id)

    change_status(report, ReportStatus.IN_PROGRESS if data.is_draft else ReportStatus.DONE)
    await add_event(
        db,
        report_id=report.id,
        type=EventType.ACTION_RECORDED,
        actor_id=user.id,
        ref_kind="action",
        ref_id=action.id,
    )
    if not data.is_draft:
        await close_open_requests(db, report)
        await add_event(db, report_id=report.id, type=EventType.COMPLETED, actor_id=user.id)
    result = _saved_action(report, action)
    await db.commit()
    return result


async def get_final_report(db: AsyncSession, code: str, user: User) -> FinalReportResponse:
    report = await get_viewable_report(db, code, user)
    if report.status != ReportStatus.DONE:
        raise AppError(ErrorCode.INVALID_STATE, "완료된 제보만 완료 보고서를 볼 수 있습니다.")
    action = await db.scalar(
        select(Action).where(Action.report_id == report.id, Action.is_draft.is_(False))
    )
    if action is None:
        raise AppError(ErrorCode.NOT_FOUND, "완료된 조치 기록을 찾을 수 없습니다.")

    assignee = await db.get(User, report.assignee_id) if report.assignee_id is not None else None
    recorder = await db.get(User, action.updated_by) if action.updated_by is not None else None
    latest = await get_latest_ai_report(db, report.id)
    ai_report = await get_version(db, code, latest.version, user) if latest else None
    photos = await _action_files(db, action.id)
    return FinalReportResponse(
        id=report.code,
        title=report.title,
        location=report.location_text,
        equipment=report.equipment_text,
        completed_at=report.completed_at,
        assignee=assignee,
        submission=await build_report_submission(db, report),
        ai_report=ai_report,
        info_responses=await list_response_details(db, report),
        action=FinalActionResponse(
            finding=action.finding,
            action_taken=action.action_taken,
            photos=[PhotoRef(id=file.id, url=file_url(file.id)) for file in photos],
            recorded_by=recorder,
        ),
    )

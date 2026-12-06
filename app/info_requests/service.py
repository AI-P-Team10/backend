"""추가 정보 요청·답변 (3단계).

흐름
  1) 관리자 요청   POST /reports/{id}/info-requests
       → 요청(open) 저장, 제보 awaiting_info=true, 타임라인 INFO_REQUESTED
  2) 작업자 답변   POST /info-requests/{id}/responses
       → 추가 제출 저장 + 사진 연결(additional), 요청 answered,
         awaiting_info=false, INFO_SUBMITTED
  3) 관리자가 답변을 보고 AI 보고서를 다시 생성하면 추가 사진·설명이 입력에 들어간다 (ai_reports)

한 제보에 답변 안 된 요청은 하나만 둔다. 그래서 답변하면 awaiting_info 를 바로 false 로 바꾼다.
조치 완료 때는 close_open_requests() 로 답변 안 된 요청을 closed 로 닫는다.
"""

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.schemas import UserRef
from app.files.service import (
    attach_files,
    file_url,
    get_attachable_files,
    get_info_response_photos,
    get_info_responses_photos,
)
from app.info_requests.models import InfoRequest, InfoRequestStatus, InfoResponse
from app.info_requests.queries import list_report_responses_with_request
from app.info_requests.schemas import (
    InfoRequestCreate,
    InfoRequestCreateResponse,
    InfoRequestRef,
    InfoRequestResponse,
    InfoResponseCreate,
    InfoResponseCreateResponse,
    InfoResponseDetail,
)
from app.reports.models import Report, ReportStatus
from app.reports.schemas import PhotoRef
from app.reports.service import ensure_can_view, get_viewable_report
from app.timeline.models import EventType
from app.timeline.service import add_event
from app.users.models import User


async def _get_request(db: AsyncSession, request_id: int) -> InfoRequest:
    request = await db.get(InfoRequest, request_id)
    if request is None:
        raise AppError(ErrorCode.NOT_FOUND, "추가 정보 요청을 찾을 수 없습니다.")
    return request


async def create_request(
    db: AsyncSession, code: str, user: User, data: InfoRequestCreate
) -> InfoRequestCreateResponse:
    """관리자 추가 정보 요청. 받는 사람은 제보자다.
    완료된 제보이거나 답변 안 된 요청이 이미 있으면 409."""
    report = await get_viewable_report(db, code, user)
    # 두 관리자가 동시에 보내도 열린 요청이 하나만 생기도록 제보 행을 잠그고 다시 읽는다
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)
    if report.status == ReportStatus.DONE:
        raise AppError(
            ErrorCode.INVALID_STATE, "조치가 완료된 제보에는 추가 정보를 요청할 수 없습니다."
        )
    open_request = await db.scalar(
        select(InfoRequest.id).where(
            InfoRequest.report_id == report.id, InfoRequest.status == InfoRequestStatus.OPEN
        )
    )
    if open_request is not None:
        raise AppError(
            ErrorCode.INVALID_STATE, "작업자가 아직 답변하지 않은 추가 정보 요청이 있습니다."
        )

    request = InfoRequest(
        report_id=report.id,
        requested_by=user.id,
        target_user_id=report.reporter_id,
        message=data.message,
        status=InfoRequestStatus.OPEN,
        created_at=datetime.now(UTC),
    )
    db.add(request)
    await db.flush()
    report.awaiting_info = True
    await add_event(
        db,
        report_id=report.id,
        type=EventType.INFO_REQUESTED,
        actor_id=user.id,
        detail=data.message,
        ref_kind="info_request",
        ref_id=request.id,
    )
    await db.commit()
    return InfoRequestCreateResponse(
        id=request.id, report_id=report.code, status=request.status, created_at=request.created_at
    )


async def get_request(db: AsyncSession, request_id: int, user: User) -> InfoRequestResponse:
    """추가 정보 요청 보기. 권한은 제보 상세와 같다 (작업자 본인 제보, 관리자 같은 사업장)."""
    request = await _get_request(db, request_id)
    report = await db.get(Report, request.report_id)
    ensure_can_view(report, user)
    requester = await db.get(User, request.requested_by)
    response_id = await db.scalar(
        select(InfoResponse.id).where(InfoResponse.request_id == request.id).limit(1)
    )
    return InfoRequestResponse(
        id=request.id,
        report_id=report.code,
        message=request.message,
        status=request.status,
        requested_by=requester,
        created_at=request.created_at,
        answered_at=request.answered_at,
        response_id=response_id,
    )


async def create_response(
    db: AsyncSession, request_id: int, user: User, data: InfoResponseCreate
) -> InfoResponseCreateResponse:
    """작업자 답변
    1. 요청 확인: 없으면 404, 본인이 받은 요청이 아니면 403
    2. 상태 확인: 이미 답변했거나 완료된 제보면 409 (요청 행을 잠가 두 번 답변하지 않게)
    3. 사진 확인: 본인이 올렸고 아직 연결 안 된 사진 (아니면 400)
    4. 추가 제출 저장 + 사진 연결(additional, 보낸 순서)
    5. 요청 answered, 제보 awaiting_info=false, 타임라인 INFO_SUBMITTED → 한 번에 commit
    """
    request = await _get_request(db, request_id)
    report = await db.get(Report, request.report_id)
    ensure_can_view(report, user)
    if request.target_user_id != user.id:
        raise AppError(ErrorCode.FORBIDDEN, "본인에게 온 요청에만 답변할 수 있습니다.")

    # 조치 완료와 동일하게 제보 → 요청 순서로 잠근다.
    report = await db.get(Report, report.id, with_for_update=True, populate_existing=True)
    request = await db.get(InfoRequest, request.id, with_for_update=True, populate_existing=True)
    if request.status == InfoRequestStatus.ANSWERED:
        raise AppError(ErrorCode.INVALID_STATE, "이미 답변한 요청입니다.")
    if request.status == InfoRequestStatus.CLOSED:
        raise AppError(ErrorCode.INVALID_STATE, "닫힌 요청입니다.")
    if report.status == ReportStatus.DONE:
        raise AppError(ErrorCode.INVALID_STATE, "조치가 완료된 제보입니다.")
    files = await get_attachable_files(db, user, data.file_ids) if data.file_ids else []

    now = datetime.now(UTC)
    response = InfoResponse(
        request_id=request.id,
        report_id=report.id,
        responder_id=user.id,
        description=data.description,
        created_at=now,
    )
    db.add(response)
    await db.flush()
    attach_files(files, info_response_id=response.id)

    request.status = InfoRequestStatus.ANSWERED
    request.answered_at = now
    report.awaiting_info = False
    await add_event(
        db,
        report_id=report.id,
        type=EventType.INFO_SUBMITTED,
        actor_id=user.id,
        detail=f"사진 {len(files)}장 첨부" if files else "설명만 제출",
        ref_kind="info_response",
        ref_id=response.id,
    )
    await db.commit()
    return InfoResponseCreateResponse(
        id=response.id, info_request_id=request.id, created_at=response.created_at
    )


async def close_open_requests(db: AsyncSession, report: Report) -> int:
    """제보의 답변 안 된 요청을 closed 로 닫고 awaiting_info 를 false 로 바꾼다.
    닫은 요청 개수를 돌려준다.

    조치 완료(done) 처리에서 호출한다. 타임라인 이벤트는 남기지 않는다 (완료 이벤트로 충분).
    commit 은 호출한 쪽에서 한다. 동시 답변과 겹치지 않게 호출 전에 제보 행을 잠가 두는 것이 좋다.
    """
    requests = (
        await db.scalars(
            select(InfoRequest)
            .where(InfoRequest.report_id == report.id, InfoRequest.status == InfoRequestStatus.OPEN)
            .with_for_update()
        )
    ).all()
    for request in requests:
        request.status = InfoRequestStatus.CLOSED
    report.awaiting_info = False
    await db.flush()
    return len(requests)


async def get_response(db: AsyncSession, response_id: int, user: User) -> InfoResponseDetail:
    """추가 제출 내용 보기. 권한은 제보 상세와 같다."""
    response = await db.get(InfoResponse, response_id)
    if response is None:
        raise AppError(ErrorCode.NOT_FOUND, "추가 제출 내용을 찾을 수 없습니다.")
    report = await db.get(Report, response.report_id)
    ensure_can_view(report, user)
    request = await db.get(InfoRequest, response.request_id)
    responder = await db.get(User, response.responder_id)
    photos = await get_info_response_photos(db, response.id)
    return _response_detail(
        response,
        report.code,
        request.message,
        UserRef.model_validate(responder),
        [PhotoRef(id=p.id, url=file_url(p.id)) for p in photos],
    )


async def list_response_details(db: AsyncSession, report: Report) -> list[InfoResponseDetail]:
    """호출자가 권한을 검사한 제보의 추가 제출 상세를 일괄 조회한다."""
    rows = await list_report_responses_with_request(db, report.id)
    if not rows:
        return []
    responders = {
        user.id: UserRef.model_validate(user)
        for user in await db.scalars(
            select(User).where(User.id.in_({response.responder_id for response, _ in rows}))
        )
    }
    photos: defaultdict[int, list[PhotoRef]] = defaultdict(list)
    for file in await get_info_responses_photos(db, [response.id for response, _ in rows]):
        photos[file.info_response_id].append(PhotoRef(id=file.id, url=file_url(file.id)))
    return [
        _response_detail(
            response, report.code, message, responders[response.responder_id], photos[response.id]
        )
        for response, message in rows
    ]


def _response_detail(
    response: InfoResponse,
    code: str,
    message: str,
    responder: UserRef,
    photos: list[PhotoRef],
) -> InfoResponseDetail:
    return InfoResponseDetail(
        id=response.id,
        report_id=code,
        info_request=InfoRequestRef(id=response.request_id, message=message),
        submitted_by=responder,
        created_at=response.created_at,
        photos=photos,
        description=response.description,
    )

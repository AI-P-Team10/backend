from fastapi import APIRouter, status

from app.auth.dependencies import CurrentUser, ManagerUser, WorkerUser
from app.db.session import DbSession
from app.info_requests import service
from app.info_requests.schemas import (
    InfoRequestCreate,
    InfoRequestCreateResponse,
    InfoRequestResponse,
    InfoResponseCreate,
    InfoResponseCreateResponse,
    InfoResponseDetail,
)

# 요청 만들기는 제보 아래, 나머지는 요청·답변 id 로 접근한다
router = APIRouter(tags=["info-requests"])


@router.post(
    "/reports/{report_id}/info-requests",
    status_code=status.HTTP_201_CREATED,
    summary="추가 정보 요청 보내기",
)
async def create_info_request(
    report_id: str, body: InfoRequestCreate, user: ManagerUser, db: DbSession
) -> InfoRequestCreateResponse:
    """관리자만, 같은 사업장 제보. 받는 사람은 제보한 작업자다.
    제보의 `awaiting_info`가 true 가 되고 타임라인에 INFO_REQUESTED 가 남는다.
    완료된 제보이거나 답변 안 된 요청이 이미 있으면 409."""
    return await service.create_request(db, report_id, user, body)


@router.get("/info-requests/{request_id}", summary="추가 정보 요청 보기")
async def get_info_request(
    request_id: int, user: CurrentUser, db: DbSession
) -> InfoRequestResponse:
    """W09 「추가 정보 요청」, 타임라인 `ref.kind = info_request`. 권한은 제보 상세와 같다.
    `status`가 answered 면 답변 폼 대신 `response_id`로 추가 제출 내용을 보여준다."""
    return await service.get_request(db, request_id, user)


@router.post(
    "/info-requests/{request_id}/responses",
    status_code=status.HTTP_201_CREATED,
    summary="추가 정보 보내기",
)
async def create_info_response(
    request_id: int, body: InfoResponseCreate, user: WorkerUser, db: DbSession
) -> InfoResponseCreateResponse:
    """요청받은 작업자만. 사진은 먼저 `POST /files`로 올리고 id 를 `file_ids`에 넣는다.
    사진과 설명 중 하나는 있어야 한다. 요청은 answered, 제보 `awaiting_info`는 false 가 되고
    타임라인에 INFO_SUBMITTED 가 남는다. 이미 답변했거나 완료된 제보면 409."""
    return await service.create_response(db, request_id, user, body)


@router.get("/info-responses/{response_id}", summary="추가 제출 내용")
async def get_info_response(
    response_id: int, user: CurrentUser, db: DbSession
) -> InfoResponseDetail:
    """「추가 제출 내용」 모달. 타임라인 `ref.kind = info_response`,
    제보 상세 `info_responses[].id`로 연다.
    권한은 제보 상세와 같다. 사진은 보낸 순서대로 서명 URL."""
    return await service.get_response(db, response_id, user)

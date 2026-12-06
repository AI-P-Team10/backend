from fastapi import APIRouter

from app.auth.dependencies import CurrentUser, WorkerUser
from app.db.session import DbSession
from app.users import service
from app.users.schemas import UserProfileResponse, UserProfileUpdate, UserSummaryResponse

router = APIRouter(prefix="/me", tags=["users"])


@router.get("", summary="내 정보 조회")
async def get_profile(user: CurrentUser, db: DbSession) -> UserProfileResponse:
    return await service.get_profile(db, user)


@router.patch("", summary="내 정보 수정")
async def update_profile(
    data: UserProfileUpdate, user: CurrentUser, db: DbSession
) -> UserProfileResponse:
    return await service.update_profile(db, user, data)


@router.get("/summary", summary="작업자 홈 요약")
async def get_summary(user: WorkerUser, db: DbSession) -> UserSummaryResponse:
    return await service.get_summary(db, user)

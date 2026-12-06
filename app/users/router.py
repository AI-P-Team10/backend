from fastapi import APIRouter

from app.auth.dependencies import CurrentUser
from app.db.session import DbSession
from app.users import service
from app.users.schemas import UserProfileResponse, UserProfileUpdate

router = APIRouter(prefix="/me", tags=["users"])


@router.get("", summary="내 정보 조회")
async def get_profile(user: CurrentUser, db: DbSession) -> UserProfileResponse:
    return await service.get_profile(db, user)


@router.patch("", summary="내 정보 수정")
async def update_profile(
    data: UserProfileUpdate, user: CurrentUser, db: DbSession
) -> UserProfileResponse:
    return await service.update_profile(db, user, data)

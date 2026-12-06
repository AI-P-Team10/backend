from fastapi import APIRouter

from app.auth import service
from app.auth.dependencies import CurrentUser
from app.auth.schemas import LoginCreate, LoginResponse
from app.db.session import DbSession

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", summary="로그인")
async def login(data: LoginCreate, db: DbSession) -> LoginResponse:
    return await service.login(db, data)


@router.post("/logout", summary="로그아웃")
async def logout(user: CurrentUser) -> dict[str, object]:
    """클라이언트가 토큰을 삭제한다. 발급된 토큰은 만료까지 유효하다."""
    return {}

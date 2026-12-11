from fastapi import APIRouter

from app.auth import service
from app.auth.dependencies import CurrentClaims, CurrentUser
from app.auth.schemas import LoginCreate, LoginResponse, RefreshCreate, TokenResponse
from app.db.session import DbSession

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", summary="로그인")
async def login(data: LoginCreate, db: DbSession) -> LoginResponse:
    return await service.login(db, data)


@router.post("/refresh", summary="토큰 재발급")
async def refresh(data: RefreshCreate, db: DbSession) -> TokenResponse:
    """Refresh Token 으로 새 Access·Refresh Token 을 받는다. 보낸 Refresh Token 은 다시 쓸 수 없다.

    이미 쓴 Refresh Token 을 다시 보내면 그 로그인 세션 전체가 폐기되어 다시 로그인해야 한다.
    """
    return await service.refresh(db, data)


@router.post("/logout", summary="로그아웃")
async def logout(user: CurrentUser, claims: CurrentClaims, db: DbSession) -> dict[str, object]:
    """이 로그인 세션의 Refresh Token 을 폐기한다. Access Token 은 만료(기본 5분)까지 유효하다."""
    await service.logout(db, claims)
    return {}

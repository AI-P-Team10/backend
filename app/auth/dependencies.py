"""Bearer 인증 및 역할 의존성."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.tokens import AccessClaims, decode_access_token
from app.core.errors import AppError, ErrorCode
from app.db.session import DbSession
from app.users.models import User, UserRole

bearer = HTTPBearer(auto_error=False)


async def get_access_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> AccessClaims:
    if credentials is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "로그인이 필요합니다.")
    return decode_access_token(credentials.credentials)


CurrentClaims = Annotated[AccessClaims, Depends(get_access_claims)]


async def get_current_user(db: DbSession, claims: CurrentClaims) -> User:
    user = await db.get(User, claims.user_id)
    if user is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "로그인이 필요합니다.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_manager(user: CurrentUser) -> User:
    if user.role != UserRole.MANAGER:
        raise AppError(ErrorCode.FORBIDDEN, "관리자만 사용할 수 있습니다.")
    return user


async def require_worker(user: CurrentUser) -> User:
    if user.role != UserRole.WORKER:
        raise AppError(ErrorCode.FORBIDDEN, "작업자만 사용할 수 있습니다.")
    return user


ManagerUser = Annotated[User, Depends(require_manager)]
WorkerUser = Annotated[User, Depends(require_worker)]

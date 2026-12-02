"""인증 의존성.

[임시 인증] 로그인 API 완성 전까지 `X-User-Id` 헤더 값으로 사용자를 지정한다.
로그인(JWT) 구현 시 get_current_user 의 *내부만* 교체한다. 이름과 반환 타입(User)은 유지.
"""

from typing import Annotated

from fastapi import Depends, Header

from app.core.errors import AppError, ErrorCode
from app.db.session import DbSession
from app.users.models import User, UserRole


async def get_current_user(
    db: DbSession,
    x_user_id: Annotated[int | None, Header(description="[임시 인증] 사용자 ID")] = None,
) -> User:
    if x_user_id is None:
        raise AppError(ErrorCode.UNAUTHORIZED, "로그인이 필요합니다.")
    user = await db.get(User, x_user_id)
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

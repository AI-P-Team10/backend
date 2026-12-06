from functools import lru_cache
from secrets import token_urlsafe

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.schemas import LoginCreate, LoginResponse, LoginUserResponse
from app.auth.tokens import create_access_token
from app.core.errors import AppError, ErrorCode
from app.users.models import Site, User

password_hasher = PasswordHash.recommended()


@lru_cache
def _dummy_hash() -> str:
    return password_hasher.hash(token_urlsafe())


def _verify_password(password: str, stored_hash: str | None) -> bool:
    if not stored_hash:
        password_hasher.verify(password, _dummy_hash())
        return False
    try:
        return password_hasher.verify(password, stored_hash)
    except (UnknownHashError, ValueError):
        password_hasher.verify(password, _dummy_hash())
        return False


async def login(db: AsyncSession, data: LoginCreate) -> LoginResponse:
    user = await db.scalar(select(User).where(User.email == data.email))
    stored_hash = user.password_hash if user else None
    valid = await run_in_threadpool(_verify_password, data.password.get_secret_value(), stored_hash)
    if user is None or not valid:
        raise AppError(ErrorCode.UNAUTHORIZED, "이메일 또는 비밀번호가 올바르지 않습니다.")

    site = await db.get(Site, user.site_id) if user.site_id is not None else None
    return LoginResponse(
        token=create_access_token(user.id),
        user=LoginUserResponse(
            id=user.id,
            name=user.name,
            role=user.role,
            team=user.team,
            site=site.name if site else None,
        ),
    )

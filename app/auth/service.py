import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from secrets import token_urlsafe

from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.auth.models import RefreshToken
from app.auth.schemas import (
    LoginCreate,
    LoginResponse,
    LoginUserResponse,
    RefreshCreate,
    TokenResponse,
)
from app.auth.tokens import (
    AccessClaims,
    create_access_token,
    hash_refresh_token,
    new_refresh_token,
)
from app.core.config import settings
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
    # 만료된 이전 토큰은 로그인할 때 정리한다 (사용자당 최대 14일치만 남음)
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.user_id == user.id, RefreshToken.expires_at <= datetime.now(UTC)
        )
    )
    tokens = _issue_tokens(db, user.id, uuid.uuid4())
    await db.commit()
    return LoginResponse(
        token=tokens.token,
        refresh_token=tokens.refresh_token,
        user=LoginUserResponse(
            id=user.id,
            name=user.name,
            role=user.role,
            team=user.team,
            site=site.name if site else None,
        ),
    )


def _issue_tokens(db: AsyncSession, user_id: int, family_id: uuid.UUID) -> TokenResponse:
    """Access Token 과 새 Refresh Token 을 만든다.

    Refresh Token 은 해시만 저장한다. commit 은 호출한 쪽에서 한다.
    """
    raw = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user_id,
            family_id=family_id,
            token_hash=hash_refresh_token(raw),
            expires_at=datetime.now(UTC) + timedelta(days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    return TokenResponse(token=create_access_token(user_id, family_id), refresh_token=raw)


async def _revoke_family(db: AsyncSession, family_id: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def refresh(db: AsyncSession, data: RefreshCreate) -> TokenResponse:
    """Refresh Token 회전. 쓴 토큰은 사용 처리하고 같은 family 로 새 토큰을 발급한다.

    이미 쓴 토큰이 다시 오면 탈취(재사용)로 보고 family 전체를 폐기한다.
    정상 사용자도 다음 refresh 에서 401 을 받아 다시 로그인하게 된다.
    """
    token_hash = hash_refresh_token(data.refresh_token.get_secret_value())
    # 같은 토큰으로 동시에 요청이 와도 한 번만 회전되도록 행을 잠근다
    token = await db.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    )
    if token is None or token.revoked_at is not None:
        raise AppError(ErrorCode.UNAUTHORIZED, "다시 로그인해 주세요.")
    if token.used_at is not None:
        await _revoke_family(db, token.family_id)
        await db.commit()
        raise AppError(ErrorCode.UNAUTHORIZED, "이미 사용된 토큰입니다. 다시 로그인해 주세요.")
    if token.expires_at <= datetime.now(UTC):
        raise AppError(ErrorCode.UNAUTHORIZED, "로그인이 만료되었습니다. 다시 로그인해 주세요.")

    token.used_at = datetime.now(UTC)
    tokens = _issue_tokens(db, token.user_id, token.family_id)
    await db.commit()
    return tokens


async def logout(db: AsyncSession, claims: AccessClaims) -> None:
    """이 로그인 세션의 Refresh Token 을 모두 폐기한다.

    Access Token 은 서버에 저장하지 않으므로 만료(기본 5분)까지 유효하다.
    """
    if claims.family_id is not None:
        await _revoke_family(db, claims.family_id)
        await db.commit()

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import settings
from app.core.errors import AppError, ErrorCode

ALGORITHM = "HS256"
MAX_USER_ID = 2**31 - 1  # users.id is a PostgreSQL INTEGER.


def get_jwt_secret() -> str:
    secret = settings.JWT_SECRET.get_secret_value() if settings.JWT_SECRET is not None else ""
    if len(secret.encode()) < 32:
        raise AppError(ErrorCode.INTERNAL_ERROR, "JWT 서명 키가 설정되지 않았습니다.")
    if secret == settings.FILE_URL_SECRET:
        raise AppError(ErrorCode.INTERNAL_ERROR, "JWT 서명 키 설정이 올바르지 않습니다.")
    return secret


@dataclass(frozen=True)
class AccessClaims:
    user_id: int
    family_id: uuid.UUID | None  # 로그인 세션(Refresh Token family). 로그아웃 때 폐기 대상


def create_access_token(user_id: int, family_id: uuid.UUID | None = None) -> str:
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    claims: dict[str, object] = {"sub": str(user_id), "exp": expires_at}
    if family_id is not None:
        claims["sid"] = str(family_id)
    return jwt.encode(claims, get_jwt_secret(), algorithm=ALGORITHM)


def new_refresh_token() -> str:
    """Refresh Token 원문. 클라이언트에만 주고 DB 에는 hash_refresh_token() 값을 저장한다."""
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def decode_access_token(token: str) -> AccessClaims:
    secret = get_jwt_secret()
    try:
        claims = jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
        )
        subject = claims["sub"]
        if not isinstance(subject, str):
            raise ValueError
        user_id = int(subject)
        if not 0 < user_id <= MAX_USER_ID or subject != str(user_id):
            raise ValueError
        sid = claims.get("sid")
        family_id = uuid.UUID(sid) if sid is not None else None
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError, OverflowError):
        raise AppError(ErrorCode.UNAUTHORIZED, "유효하지 않은 인증 토큰입니다.") from None
    return AccessClaims(user_id=user_id, family_id=family_id)

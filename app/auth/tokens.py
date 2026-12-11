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


def create_access_token(user_id: int) -> str:
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(
        {"sub": str(user_id), "exp": expires_at},
        get_jwt_secret(),
        algorithm=ALGORITHM,
    )


def decode_access_token(token: str) -> int:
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
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise AppError(ErrorCode.UNAUTHORIZED, "유효하지 않은 인증 토큰입니다.") from None
    return user_id

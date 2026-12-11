from pydantic import EmailStr, Field, SecretStr

from app.core.schemas import Schema, UserRef
from app.users.models import UserRole


class LoginCreate(Schema):
    email: EmailStr = Field(max_length=255)
    password: SecretStr = Field(min_length=1)


class LoginUserResponse(UserRef):
    role: UserRole
    team: str | None
    site: str | None


class RefreshCreate(Schema):
    refresh_token: SecretStr = Field(min_length=1, max_length=255)


class TokenResponse(Schema):
    token: str  # Access Token (Bearer)
    refresh_token: str  # 한 번만 쓸 수 있다. 새로 받으면 이전 값은 버린다


class LoginResponse(TokenResponse):
    user: LoginUserResponse

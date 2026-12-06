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


class LoginResponse(Schema):
    token: str
    user: LoginUserResponse

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser, ManagerUser, WorkerUser
from app.auth.models import RefreshToken
from app.auth.service import password_hasher
from app.auth.tokens import hash_refresh_token
from app.core.config import Settings
from app.core.errors import register_exception_handlers
from app.db.session import get_db
from app.users.models import Site, User, UserRole
from tests.images import JPEG

TEST_SECRET = "auth-tests-only-secret-with-at-least-32-bytes"
PASSWORD = "auth-test-password"
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"
REFRESH = "/api/v1/auth/refresh"

dummy_app = FastAPI()
register_exception_handlers(dummy_app)


@dummy_app.get("/me")
async def me(user: CurrentUser) -> dict[str, int]:
    return {"id": user.id}


@dummy_app.get("/manager-only")
async def manager_only(user: ManagerUser) -> dict[str, int]:
    return {"id": user.id}


@dummy_app.get("/worker-only")
async def worker_only(user: WorkerUser) -> dict[str, int]:
    return {"id": user.id}


@pytest.fixture(autouse=True)
def jwt_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.delenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", raising=False)
    monkeypatch.setattr("app.auth.tokens.settings", Settings(_env_file=None))


@pytest.fixture(scope="module")
def test_password_hash() -> str:
    return password_hasher.hash(PASSWORD)


@pytest.fixture
async def users(db: AsyncSession, test_password_hash: str) -> dict[str, User]:
    site = Site(name="Site A")
    db.add(site)
    await db.flush()
    users = {
        "worker": User(
            email="worker@example.com",
            password_hash=test_password_hash,
            name="Worker",
            role=UserRole.WORKER,
            site_id=site.id,
            team="Operations",
        ),
        "manager": User(
            email="manager@example.com",
            password_hash=test_password_hash,
            name="Manager",
            role=UserRole.MANAGER,
            site_id=site.id,
        ),
        "unset": User(
            email="unset@example.com",
            password_hash="!seed-password-not-set",
            name="Unset",
            role=UserRole.WORKER,
        ),
    }
    db.add_all(users.values())
    await db.flush()
    return users


@pytest.fixture
async def auth_client(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield db

    dummy_app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(
        transport=ASGITransport(app=dummy_app), base_url="http://test"
    ) as client:
        yield client
    dummy_app.dependency_overrides.clear()


async def login_tokens(client: AsyncClient, user: User) -> dict[str, str]:
    response = await client.post(LOGIN, json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 200
    return response.json()


async def login_token(client: AsyncClient, user: User) -> str:
    return (await login_tokens(client, user))["token"]


async def refresh(client: AsyncClient, refresh_token: str) -> tuple[int, dict[str, object]]:
    response = await client.post(REFRESH, json={"refresh_token": refresh_token})
    return response.status_code, response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize(("setting", "minutes"), [(None, 5), ("15", 15)])
async def test_configured_token_expiration(
    client: AsyncClient,
    auth_client: AsyncClient,
    users: dict[str, User],
    monkeypatch: pytest.MonkeyPatch,
    setting: str | None,
    minutes: int,
) -> None:
    if setting is not None:
        monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", setting)
    monkeypatch.setattr("app.auth.tokens.settings", Settings(_env_file=None))

    now = datetime(2026, 12, 11, 0, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return now

    monkeypatch.setattr("app.auth.tokens.datetime", Clock)
    token = await login_token(client, users["worker"])
    claims = jwt.decode(token, TEST_SECRET, algorithms=["HS256"], options={"verify_exp": False})
    expires_at = now + timedelta(minutes=minutes)
    assert claims["exp"] == int(expires_at.timestamp())

    monkeypatch.setattr(jwt.api_jwt, "datetime", Clock)
    now = expires_at - timedelta(seconds=1)
    assert (await auth_client.get("/me", headers=bearer(token))).status_code == 200
    now = expires_at
    response = await auth_client.get("/me", headers=bearer(token))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("setting", ["", "0", "-1", "1.5", "invalid"])
def test_invalid_token_lifetime(monkeypatch: pytest.MonkeyPatch, setting: str) -> None:
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", setting)
    with pytest.raises(ValidationError, match="JWT_ACCESS_TOKEN_EXPIRE_MINUTES"):
        Settings(_env_file=None)


@pytest.mark.parametrize("role", ["worker", "manager"])
async def test_login(client: AsyncClient, users: dict[str, User], role: str) -> None:
    user = users[role]
    response = await client.post(LOGIN, json={"email": user.email, "password": PASSWORD})
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"token", "refresh_token", "user"}
    assert data["user"] == {
        "id": user.id,
        "name": user.name,
        "role": role,
        "team": user.team,
        "site": "Site A",
    }
    claims = jwt.decode(data["token"], TEST_SECRET, algorithms=["HS256"])
    assert claims["sub"] == str(user.id)
    assert 295 <= claims["exp"] - datetime.now(UTC).timestamp() <= 300


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("unknown@example.com", PASSWORD),
        ("worker@example.com", "wrong-password"),
        ("unset@example.com", PASSWORD),
    ],
)
async def test_invalid_login(
    client: AsyncClient, users: dict[str, User], email: str, password: str
) -> None:
    response = await client.post(LOGIN, json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "worker@example.com"},
        {"password": PASSWORD},
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "worker@example.com", "password": 123},
        {"email": "worker@example.com", "password": ""},
    ],
)
async def test_invalid_login_body(client: AsyncClient, body: dict[str, object]) -> None:
    response = await client.post(LOGIN, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_current_user(
    client: AsyncClient, auth_client: AsyncClient, users: dict[str, User]
) -> None:
    user = users["worker"]
    response = await auth_client.get("/me", headers=bearer(await login_token(client, user)))
    assert response.status_code == 200
    assert response.json() == {"id": user.id}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Basic abc"}, bearer("not-a-jwt")],
)
async def test_bad_authorization(auth_client: AsyncClient, headers: dict[str, str]) -> None:
    response = await auth_client.get("/me", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_legacy_header_is_rejected(auth_client: AsyncClient, users: dict[str, User]) -> None:
    response = await auth_client.get("/me", headers={"X-User-Id": str(users["worker"].id)})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "case", ["tampered", "expired", "no_sub", "no_exp", "unknown_user", "wrong_algorithm"]
)
async def test_invalid_token(auth_client: AsyncClient, users: dict[str, User], case: str) -> None:
    now = datetime.now(UTC)
    claims = {"sub": str(users["worker"].id), "exp": now + timedelta(minutes=60)}
    if case == "expired":
        claims["exp"] = now - timedelta(seconds=1)
    elif case == "no_sub":
        del claims["sub"]
    elif case == "no_exp":
        del claims["exp"]
    elif case == "unknown_user":
        claims["sub"] = str(2**31 - 1)

    algorithm = "HS384" if case == "wrong_algorithm" else "HS256"
    key = TEST_SECRET + "0123456789" if algorithm == "HS384" else TEST_SECRET
    token = jwt.encode(claims, key, algorithm=algorithm)
    if case == "tampered":
        message, signature = token.rsplit(".", 1)
        first = "A" if signature[0] != "A" else "B"
        token = f"{message}.{first}{signature[1:]}"

    response = await auth_client.get("/me", headers=bearer(token))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    ("role", "path"), [("worker", "/manager-only"), ("manager", "/worker-only")]
)
async def test_wrong_role(
    client: AsyncClient, auth_client: AsyncClient, users: dict[str, User], role: str, path: str
) -> None:
    token = await login_token(client, users[role])
    response = await auth_client.get(path, headers=bearer(token))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_logout(client: AsyncClient, users: dict[str, User]) -> None:
    token = await login_token(client, users["worker"])
    for _ in range(2):
        response = await client.post(LOGOUT, headers=bearer(token))
        assert response.status_code == 200
        assert response.json() == {}


async def test_logout_requires_token(client: AsyncClient) -> None:
    response = await client.post(LOGOUT)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_jwt_and_signed_photo_url(client: AsyncClient, users: dict[str, User]) -> None:
    headers = bearer(await login_token(client, users["worker"]))
    locations = await client.get("/api/v1/locations", headers=headers)
    assert locations.status_code == 200

    uploaded = await client.post(
        "/api/v1/files", headers=headers, files={"file": ("photo.jpg", JPEG, "image/jpeg")}
    )
    assert uploaded.status_code == 201
    downloaded = await client.get(f"/api/v1{uploaded.json()['url']}")
    assert downloaded.status_code == 200
    assert downloaded.content == JPEG


async def test_login_stores_only_refresh_token_hash(
    client: AsyncClient, db: AsyncSession, users: dict[str, User]
) -> None:
    data = await login_tokens(client, users["worker"])
    row = await db.scalar(select(RefreshToken).where(RefreshToken.user_id == users["worker"].id))
    assert row is not None
    assert row.token_hash == hash_refresh_token(data["refresh_token"]) != data["refresh_token"]
    assert row.used_at is None and row.revoked_at is None
    remaining = (row.expires_at - datetime.now(UTC)).total_seconds()
    assert 14 * 86400 - 60 <= remaining <= 14 * 86400
    claims = jwt.decode(data["token"], TEST_SECRET, algorithms=["HS256"])
    assert claims["sid"] == str(row.family_id)


async def test_refresh_rotates_tokens(
    client: AsyncClient, auth_client: AsyncClient, users: dict[str, User]
) -> None:
    first = await login_tokens(client, users["worker"])
    status, second = await refresh(client, first["refresh_token"])
    assert status == 200
    assert set(second) == {"token", "refresh_token"}
    assert second["refresh_token"] != first["refresh_token"]
    response = await auth_client.get("/me", headers=bearer(str(second["token"])))
    assert response.json() == {"id": users["worker"].id}

    def sid(token: object) -> str:
        return jwt.decode(str(token), TEST_SECRET, algorithms=["HS256"])["sid"]

    assert sid(second["token"]) == sid(first["token"])
    status, third = await refresh(client, str(second["refresh_token"]))
    assert status == 200


async def test_refresh_reuse_revokes_family(client: AsyncClient, users: dict[str, User]) -> None:
    first = await login_tokens(client, users["worker"])
    other = await login_tokens(client, users["worker"])  # 다른 기기 로그인
    status, second = await refresh(client, first["refresh_token"])
    assert status == 200

    status, body = await refresh(client, first["refresh_token"])  # 이미 쓴 토큰 재사용
    assert status == 401
    assert body["error"]["code"] == "UNAUTHORIZED"
    # 같은 family 의 최신 토큰도 폐기되어 다시 로그인해야 한다
    status, _ = await refresh(client, str(second["refresh_token"]))
    assert status == 401
    # 다른 로그인 세션은 영향이 없다
    status, _ = await refresh(client, other["refresh_token"])
    assert status == 200


async def test_refresh_expired(
    client: AsyncClient, db: AsyncSession, users: dict[str, User]
) -> None:
    data = await login_tokens(client, users["worker"])
    await db.execute(
        update(RefreshToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    status, body = await refresh(client, data["refresh_token"])
    assert status == 401
    assert body["error"]["code"] == "UNAUTHORIZED"


async def test_login_deletes_expired_refresh_tokens(
    client: AsyncClient, db: AsyncSession, users: dict[str, User]
) -> None:
    await login_tokens(client, users["worker"])
    await db.execute(
        update(RefreshToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await login_tokens(client, users["worker"])
    rows = (await db.scalars(select(RefreshToken))).all()
    assert len(rows) == 1


async def test_refresh_unknown_token(client: AsyncClient) -> None:
    status, body = await refresh(client, "not-a-refresh-token")
    assert status == 401
    assert body["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("body", [{}, {"refresh_token": ""}, {"refresh_token": 123}])
async def test_refresh_invalid_body(client: AsyncClient, body: dict[str, object]) -> None:
    response = await client.post(REFRESH, json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_logout_revokes_refresh_token(client: AsyncClient, users: dict[str, User]) -> None:
    data = await login_tokens(client, users["worker"])
    other = await login_tokens(client, users["worker"])
    response = await client.post(LOGOUT, headers=bearer(data["token"]))
    assert response.status_code == 200
    status, _ = await refresh(client, data["refresh_token"])
    assert status == 401
    status, _ = await refresh(client, other["refresh_token"])
    assert status == 200


@pytest.mark.parametrize("setting", ["0", "-1", "invalid"])
def test_invalid_refresh_token_lifetime(monkeypatch: pytest.MonkeyPatch, setting: str) -> None:
    monkeypatch.setenv("JWT_REFRESH_TOKEN_EXPIRE_DAYS", setting)
    with pytest.raises(ValidationError, match="JWT_REFRESH_TOKEN_EXPIRE_DAYS"):
        Settings(_env_file=None)

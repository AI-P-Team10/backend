import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.auth.dependencies import CurrentUser, ManagerUser
from app.core.errors import register_exception_handlers
from app.db.session import get_db
from app.users.models import User, UserRole

dummy_app = FastAPI()
register_exception_handlers(dummy_app)


@dummy_app.get("/me")
async def me(user: CurrentUser):
    return {"id": user.id, "role": user.role}


@dummy_app.get("/manager-only")
async def manager_only(user: ManagerUser):
    return {"id": user.id}


@pytest.fixture
async def users(db):
    worker = User(email="w@test.kr", password_hash="x", name="김현장", role=UserRole.WORKER)
    manager = User(email="m@test.kr", password_hash="x", name="김관리", role=UserRole.MANAGER)
    db.add_all([worker, manager])
    await db.flush()
    return worker, manager


@pytest.fixture
async def auth_client(db):
    async def override_get_db():
        yield db

    dummy_app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=dummy_app), base_url="http://test") as c:
        yield c
    dummy_app.dependency_overrides.clear()


async def test_missing_header_is_401(auth_client):
    res = await auth_client.get("/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "UNAUTHORIZED"


async def test_unknown_user_is_401(auth_client, users):
    res = await auth_client.get("/me", headers={"X-User-Id": "999999"})
    assert res.status_code == 401


async def test_current_user(auth_client, users):
    worker, _ = users
    res = await auth_client.get("/me", headers={"X-User-Id": str(worker.id)})
    assert res.status_code == 200
    assert res.json() == {"id": worker.id, "role": "worker"}


async def test_worker_cannot_access_manager_api(auth_client, users):
    worker, _ = users
    res = await auth_client.get("/manager-only", headers={"X-User-Id": str(worker.id)})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"


async def test_manager_can_access_manager_api(auth_client, users):
    _, manager = users
    res = await auth_client.get("/manager-only", headers={"X-User-Id": str(manager.id)})
    assert res.status_code == 200

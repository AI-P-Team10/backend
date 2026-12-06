from collections.abc import Callable

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.users.models import Site, User, UserRole

ME = "/api/v1/me"
ProfileUsers = tuple[User, User]
BearerHeaders = Callable[[int | None], dict[str, str]]


@pytest.fixture
async def users(db: AsyncSession) -> ProfileUsers:
    site = Site(name="A 사업장")
    db.add(site)
    await db.flush()
    worker = User(
        name="김현장",
        email="worker@example.com",
        password_hash="unused",
        role=UserRole.WORKER,
        site_id=site.id,
        team="생산팀",
        phone="010-0000-0000",
        notify_status_change=True,
        notify_info_request=True,
    )
    manager = User(
        name="김관리",
        email="manager@example.com",
        password_hash="unused",
        role=UserRole.MANAGER,
        notify_status_change=False,
        notify_info_request=True,
    )
    db.add_all([worker, manager])
    await db.flush()
    return worker, manager


async def test_get_worker_profile(
    client: AsyncClient, users: ProfileUsers, bearer_headers: BearerHeaders
) -> None:
    worker, _ = users
    response = await client.get(ME, headers=bearer_headers(worker.id))
    assert response.status_code == 200
    assert response.json() == {
        "id": worker.id,
        "name": "김현장",
        "role": "worker",
        "team": "생산팀",
        "site": "A 사업장",
        "phone": "010-0000-0000",
        "notify": {"status_change": True, "info_request": True},
    }


async def test_get_manager_profile(
    client: AsyncClient, users: ProfileUsers, bearer_headers: BearerHeaders
) -> None:
    _, manager = users
    response = await client.get(ME, headers=bearer_headers(manager.id))
    assert response.status_code == 200
    assert response.json() == {
        "id": manager.id,
        "name": "김관리",
        "role": "manager",
        "team": None,
        "site": None,
        "phone": None,
        "notify": {"status_change": False, "info_request": True},
    }


@pytest.mark.parametrize("method", ["GET", "PATCH"])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
async def test_profile_requires_auth(
    client: AsyncClient, method: str, headers: dict[str, str], bearer_headers: BearerHeaders
) -> None:
    request = {"json": {}} if method == "PATCH" else {}
    response = await client.request(method, ME, headers=headers, **request)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_patch_phone_and_notify(
    client: AsyncClient, db: AsyncSession, users: ProfileUsers, bearer_headers: BearerHeaders
) -> None:
    worker, manager = users
    headers = bearer_headers(worker.id)
    response = await client.patch(
        ME,
        headers=headers,
        json={
            "phone": "+82 10-1234-5678",
            "notify": {"status_change": False, "info_request": False},
        },
    )
    assert response.status_code == 200
    assert response.json()["phone"] == "+82 10-1234-5678"
    assert response.json()["notify"] == {"status_change": False, "info_request": False}
    assert (await client.get(ME, headers=headers)).json() == response.json()

    await db.refresh(worker)
    await db.refresh(manager)
    assert worker.phone == "+82 10-1234-5678"
    assert (worker.notify_status_change, worker.notify_info_request) == (False, False)
    assert manager.phone is None
    assert (manager.notify_status_change, manager.notify_info_request) == (False, True)


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("status_change", {"status_change": False, "info_request": True}),
        ("info_request", {"status_change": True, "info_request": False}),
    ],
)
async def test_patch_preserves_omitted_fields(
    client: AsyncClient,
    db: AsyncSession,
    users: ProfileUsers,
    bearer_headers: BearerHeaders,
    field: str,
    expected: dict[str, bool],
) -> None:
    worker, _ = users
    response = await client.patch(
        ME, headers=bearer_headers(worker.id), json={"notify": {field: False}}
    )
    assert response.status_code == 200
    assert response.json()["notify"] == expected
    assert response.json()["phone"] == "010-0000-0000"

    await db.refresh(worker)
    assert worker.phone == "010-0000-0000"
    assert worker.notify_status_change == expected["status_change"]
    assert worker.notify_info_request == expected["info_request"]


async def test_patch_null_phone_clears_it(
    client: AsyncClient, db: AsyncSession, users: ProfileUsers, bearer_headers: BearerHeaders
) -> None:
    worker, _ = users
    response = await client.patch(ME, headers=bearer_headers(worker.id), json={"phone": None})
    assert response.status_code == 200
    assert response.json()["phone"] is None
    assert response.json()["notify"] == {"status_change": True, "info_request": True}
    await db.refresh(worker)
    assert worker.phone is None


async def test_manager_empty_patch_is_noop(
    client: AsyncClient, users: ProfileUsers, bearer_headers: BearerHeaders
) -> None:
    _, manager = users
    headers = bearer_headers(manager.id)
    before = await client.get(ME, headers=headers)
    response = await client.patch(ME, headers=headers, json={"notify": {}})
    assert response.status_code == 200
    assert response.json() == before.json()


@pytest.mark.parametrize(
    "body",
    [
        {"id": 2},
        {"role": "manager"},
        {"site_id": 2},
        {"password_hash": "replacement"},
        {"email": "replacement@example.com"},
        {"notify": {"other": False}},
        {"phone": "invalid"},
        {"phone": ""},
        {"phone": 123},
        {"phone": "1" * 21},
        {"notify": None},
        {"notify": {"status_change": None}},
        {"notify": {"info_request": "false"}},
        {"notify": {"info_request": 0}},
    ],
)
async def test_patch_rejects_invalid_input(
    client: AsyncClient, users: ProfileUsers, bearer_headers: BearerHeaders, body: dict[str, object]
) -> None:
    worker, _ = users
    response = await client.patch(ME, headers=bearer_headers(worker.id), json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

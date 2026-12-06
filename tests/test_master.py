from collections.abc import Callable
from dataclasses import dataclass

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.master.models import Equipment, Location
from app.users.models import Site, User, UserRole


@dataclass
class MasterData:
    headers: dict[str, str]
    empty_site_headers: dict[str, str]
    first_location_id: int
    empty_location_id: int
    foreign_location_id: int
    equipment_id: int


@pytest.fixture
async def master_data(
    db: AsyncSession, bearer_headers: Callable[[int | None], dict[str, str]]
) -> MasterData:
    site = Site(name="사업장 A")
    foreign_site = Site(name="사업장 B")
    empty_site = Site(name="사업장 C")
    db.add_all([site, foreign_site, empty_site])
    await db.flush()

    user = User(
        site_id=site.id,
        email="worker@example.com",
        name="작업자",
        password_hash="unused",
        role=UserRole.WORKER,
    )
    empty_site_user = User(
        site_id=empty_site.id,
        email="manager@example.com",
        name="관리자",
        password_hash="unused",
        role=UserRole.MANAGER,
    )
    empty_location = Location(site_id=site.id, name="B동")
    first_location = Location(site_id=site.id, name="A동")
    foreign_location = Location(site_id=foreign_site.id, name="다른 사업장")
    db.add_all([user, empty_site_user, empty_location, first_location, foreign_location])
    await db.flush()

    equipment = Equipment(location_id=first_location.id, name="펌프 P-02")
    db.add_all([equipment, Equipment(location_id=foreign_location.id, name="외부 설비")])
    await db.flush()
    return MasterData(
        headers=bearer_headers(user.id),
        empty_site_headers=bearer_headers(empty_site_user.id),
        first_location_id=first_location.id,
        empty_location_id=empty_location.id,
        foreign_location_id=foreign_location.id,
        equipment_id=equipment.id,
    )


async def test_list_locations_filters_and_sorts(client: AsyncClient, master_data: MasterData):
    response = await client.get("/api/v1/locations", headers=master_data.headers)
    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {"id": master_data.first_location_id, "name": "A동"},
            {"id": master_data.empty_location_id, "name": "B동"},
        ]
    }


async def test_list_locations_empty(client: AsyncClient, master_data: MasterData):
    response = await client.get("/api/v1/locations", headers=master_data.empty_site_headers)
    assert response.status_code == 200
    assert response.json() == {"items": []}


async def test_list_equipment(client: AsyncClient, master_data: MasterData):
    response = await client.get(
        "/api/v1/equipment",
        headers=master_data.headers,
        params={"location_id": master_data.first_location_id},
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": master_data.equipment_id,
                "location_id": master_data.first_location_id,
                "name": "펌프 P-02",
            }
        ]
    }


@pytest.mark.parametrize("path", ["/api/v1/locations", "/api/v1/equipment?location_id=1"])
async def test_master_requires_auth(client: AsyncClient, path: str):
    response = await client.get(path)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_list_equipment_rejects_foreign_location(
    client: AsyncClient, master_data: MasterData
):
    response = await client.get(
        "/api/v1/equipment",
        headers=master_data.headers,
        params={"location_id": master_data.foreign_location_id},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("location_id", [999_999, 2**31])
async def test_list_equipment_missing_location(
    client: AsyncClient, master_data: MasterData, location_id: int
):
    response = await client.get(
        "/api/v1/equipment", headers=master_data.headers, params={"location_id": location_id}
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_list_equipment_empty(client: AsyncClient, master_data: MasterData):
    response = await client.get(
        "/api/v1/equipment",
        headers=master_data.headers,
        params={"location_id": master_data.empty_location_id},
    )
    assert response.status_code == 200
    assert response.json() == {"items": []}


@pytest.mark.parametrize(
    "query", ["", "?location_id=abc", "?location_id=1.5", "?location_id=0", "?location_id=-1"]
)
async def test_list_equipment_invalid_location(
    client: AsyncClient, master_data: MasterData, query: str
):
    response = await client.get(f"/api/v1/equipment{query}", headers=master_data.headers)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"

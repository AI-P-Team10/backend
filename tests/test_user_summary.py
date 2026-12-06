from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed import seed
from app.reports.models import Report, ReportStatus
from app.users.models import Site, User, UserRole

SUMMARY = "/api/v1/me/summary"
CREATED_AT = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
BearerHeaders = Callable[[int | None], dict[str, str]]


@pytest.fixture
async def seeded(db: AsyncSession) -> None:
    await seed(db)


def report(
    code: str,
    *,
    status: ReportStatus = ReportStatus.UNREVIEWED,
    created_at: datetime = CREATED_AT,
    is_draft: bool = False,
    reporter_id: int = 1,
    site_id: int = 1,
) -> Report:
    return Report(
        code=code,
        site_id=site_id,
        reporter_id=reporter_id,
        location_text="추가 제보 위치",
        description="테스트 제보",
        status=status,
        created_at=created_at,
        submitted_at=None if is_draft else created_at,
        is_draft=is_draft,
    )


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
async def test_summary_requires_valid_jwt(
    client: AsyncClient, bearer_headers: BearerHeaders, headers: dict[str, str]
) -> None:
    response = await client.get(SUMMARY, headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.usefixtures("seeded")
async def test_summary_rejects_manager(client: AsyncClient, bearer_headers: BearerHeaders) -> None:
    response = await client.get(SUMMARY, headers=bearer_headers(2))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.usefixtures("seeded")
async def test_summary_returns_own_reports(
    client: AsyncClient, bearer_headers: BearerHeaders
) -> None:
    response = await client.get(SUMMARY, headers=bearer_headers(1))
    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"unreviewed": 0, "in_progress": 2}
    assert [item["id"] for item in data["recent"]] == ["R-001", "R-002", "R-004"]
    assert data["recent"][0] == {
        "id": "R-001",
        "title": "배관 연결부 아래 액체 흔적",
        "location": "A동 / 생산 1구역",
        "status": "reviewing",
        "created_at": "2026-11-30T10:20:00+09:00",
    }
    assert data["recent"][-1]["status"] == "done"

    other = await client.get(SUMMARY, headers=bearer_headers(3))
    assert other.status_code == 200
    assert other.json()["counts"] == {"unreviewed": 1, "in_progress": 0}
    assert [item["id"] for item in other.json()["recent"]] == ["R-003"]


@pytest.mark.usefixtures("seeded")
async def test_summary_counts_all_submitted_reports_and_limits_recent(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    db.add_all(
        [
            report("R-005", status=ReportStatus.IN_PROGRESS),
            report("R-006"),
            report("R-007"),
            report("R-008"),
            report("R-009", is_draft=True),
            report("R-010", status=ReportStatus.REVIEWING, is_draft=True),
        ]
    )
    await db.flush()

    response = await client.get(SUMMARY, headers=bearer_headers(1))
    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"unreviewed": 3, "in_progress": 3}
    assert [item["id"] for item in data["recent"]] == ["R-008", "R-007", "R-006", "R-005", "R-001"]
    assert data["recent"][0] == {
        "id": "R-008",
        "title": None,
        "location": "추가 제보 위치",
        "status": "unreviewed",
        "created_at": "2026-12-01T10:00:00+09:00",
    }


@pytest.mark.usefixtures("seeded")
async def test_summary_empty_and_other_site_scope(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    site = Site(name="B 사업장")
    db.add(site)
    await db.flush()
    worker = User(
        site_id=site.id,
        email="new-worker@example.com",
        password_hash="unused",
        name="신규 작업자",
        role=UserRole.WORKER,
    )
    db.add(worker)
    await db.flush()
    headers = bearer_headers(worker.id)
    empty = await client.get(SUMMARY, headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"counts": {"unreviewed": 0, "in_progress": 0}, "recent": []}

    db.add(report("R-011", reporter_id=worker.id, site_id=site.id))
    await db.flush()
    original = await client.get(SUMMARY, headers=bearer_headers(1))
    assert original.status_code == 200
    assert original.json()["counts"] == {"unreviewed": 0, "in_progress": 2}
    assert [item["id"] for item in original.json()["recent"]] == ["R-001", "R-002", "R-004"]

    own = await client.get(SUMMARY, headers=headers)
    assert own.status_code == 200
    assert own.json()["counts"] == {"unreviewed": 1, "in_progress": 0}
    assert [item["id"] for item in own.json()["recent"]] == ["R-011"]

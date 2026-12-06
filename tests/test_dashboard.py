from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_reports.models import AiReport, AiReportSource
from app.dashboard import service
from app.db.seed import seed
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.reports.models import AiStatus, Report, ReportStatus
from app.users.models import Site, User, UserRole

SUMMARY = "/api/v1/dashboard/summary"
DAILY = "/api/v1/dashboard/daily"
TODAY = date(2026, 12, 6)
MIDNIGHT = datetime(2026, 12, 5, 15, tzinfo=UTC)
ZERO = {"unreviewed": 0, "reviewing": 0, "in_progress": 0, "done": 0}
BearerHeaders = Callable[[int | None], dict[str, str]]


@pytest.fixture
async def seeded(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_today_kst", lambda: TODAY)
    await seed(db)


def make_report(code: str, **overrides: object) -> Report:
    fields = {
        "code": code,
        "site_id": 1,
        "reporter_id": 1,
        "description": "대시보드 테스트",
        "location_text": "A동",
        "created_at": MIDNIGHT,
        "submitted_at": MIDNIGHT,
        "status": ReportStatus.UNREVIEWED,
    }
    return Report(**(fields | overrides))


def info_request(report_id: int, status: InfoRequestStatus) -> InfoRequest:
    return InfoRequest(
        report_id=report_id,
        requested_by=2,
        target_user_id=1,
        message="확인 요청",
        status=status,
        answered_at=MIDNIGHT if status == InfoRequestStatus.ANSWERED else None,
    )


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize("path", [SUMMARY, DAILY])
@pytest.mark.parametrize(
    ("user_id", "status", "code"), [(None, 401, "UNAUTHORIZED"), (1, 403, "FORBIDDEN")]
)
async def test_dashboard_requires_manager(
    client: AsyncClient,
    bearer_headers: BearerHeaders,
    path: str,
    user_id: int | None,
    status: int,
    code: str,
) -> None:
    response = await client.get(path, headers=bearer_headers(user_id))
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


@pytest.mark.usefixtures("seeded")
async def test_dashboard_summary(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    site = Site(name="다른 사업장")
    db.add(site)
    await db.flush()
    db.add_all(
        [
            make_report("R-005", status=ReportStatus.IN_PROGRESS),
            make_report("R-006", ai_status=AiStatus.FAILED),
            make_report("R-007", is_draft=True),
            make_report("R-008", submitted_at=None),
            make_report("R-009", site_id=site.id, ai_status=AiStatus.SUCCEEDED),
            make_report(
                "R-010", created_at=MIDNIGHT - timedelta(days=1), status=ReportStatus.IN_PROGRESS
            ),
            info_request(1, InfoRequestStatus.ANSWERED),
            info_request(1, InfoRequestStatus.OPEN),
            info_request(2, InfoRequestStatus.CLOSED),
            info_request(4, InfoRequestStatus.ANSWERED),
        ]
    )
    original = await db.scalar(select(AiReport).where(AiReport.report_id == 3))
    assert original is not None
    db.add(
        AiReport(
            report_id=3, version=2, source=AiReportSource.MANAGER_EDIT, content=original.content
        )
    )
    await db.flush()

    response = await client.get(SUMMARY, headers=bearer_headers(2))
    assert response.status_code == 200
    data = response.json()
    assert data["counts"] == {"unreviewed": 2, "reviewing": 2, "in_progress": 2, "done": 1}
    assert data["needs_attention"] == {"review_pending": 1, "info_check": 2}
    assert [item["id"] for item in data["recent"]] == [
        "R-006",
        "R-005",
        "R-010",
        "R-001",
        "R-002",
    ]
    assert data["recent"][0] == {
        "id": "R-006",
        "title": None,
        "location": "A동",
        "status": "unreviewed",
        "created_at": "2026-12-06T00:00:00+09:00",
    }


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize("has_site", [False, True])
async def test_dashboard_empty_scope(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders, has_site: bool
) -> None:
    site = Site(name="제보 없는 사업장")
    db.add(site)
    await db.flush()
    manager = User(
        email="dashboard@example.com",
        password_hash="unused",
        name="관리자",
        role=UserRole.MANAGER,
        site_id=site.id if has_site else None,
    )
    db.add(manager)
    await db.flush()
    headers = bearer_headers(manager.id)
    summary = await client.get(SUMMARY, headers=headers)
    assert summary.status_code == 200
    assert summary.json() == {
        "counts": ZERO,
        "recent": [],
        "needs_attention": {"review_pending": 0, "info_check": 0},
    }
    daily = await client.get(DAILY, headers=headers, params={"days": 1})
    assert daily.status_code == 200
    assert daily.json() == {"items": [{"date": TODAY.isoformat(), "total": 0, "by_status": ZERO}]}


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(("query", "days"), [("", 7), ("?days=1", 1), ("?days=31", 31)])
async def test_dashboard_daily_range(
    client: AsyncClient, bearer_headers: BearerHeaders, query: str, days: int
) -> None:
    response = await client.get(DAILY + query, headers=bearer_headers(2))
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["date"] for item in items] == [
        (TODAY - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)
    ]
    assert items[-1] == {"date": TODAY.isoformat(), "total": 0, "by_status": ZERO}


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize("days", ["", "0", "32", "-1", "1.0", "2.5", "abc"])
async def test_dashboard_daily_rejects_invalid_days(
    client: AsyncClient, bearer_headers: BearerHeaders, days: str
) -> None:
    response = await client.get(DAILY, headers=bearer_headers(2), params={"days": days})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.usefixtures("seeded")
async def test_dashboard_daily_kst_boundary_and_reports_filter(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    site = Site(name="다른 사업장")
    db.add(site)
    await db.flush()
    db.add_all(
        [
            make_report("R-011", created_at=MIDNIGHT - timedelta(microseconds=1)),
            make_report("R-012", submitted_at=MIDNIGHT + timedelta(days=1)),
            make_report("R-013", status=ReportStatus.IN_PROGRESS),
            make_report("R-014", status=ReportStatus.DONE),
            make_report("R-015", created_at=MIDNIGHT + timedelta(days=1)),
            make_report("R-016", is_draft=True),
            make_report("R-017", site_id=site.id),
        ]
    )
    await db.flush()
    headers = bearer_headers(2)
    response = await client.get(DAILY, headers=headers, params={"days": 2})
    assert response.status_code == 200
    items = response.json()["items"]
    assert items == [
        {"date": "2026-12-05", "total": 1, "by_status": ZERO | {"unreviewed": 1}},
        {
            "date": "2026-12-06",
            "total": 3,
            "by_status": ZERO | {"unreviewed": 1, "in_progress": 1, "done": 1},
        },
    ]
    for item in items:
        listing = await client.get(
            "/api/v1/reports", headers=headers, params={"from": item["date"], "to": item["date"]}
        )
        assert listing.status_code == 200
        assert listing.json()["total"] == item["total"] == sum(item["by_status"].values())

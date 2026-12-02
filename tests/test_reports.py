import pytest

from app.db.seed import seed

WORKER = {"X-User-Id": "1"}  # 김현장 (R-001, R-002, R-004 제보자)
MANAGER = {"X-User-Id": "2"}  # 김관리
OTHER_WORKER = {"X-User-Id": "3"}  # 이작업 (R-003 제보자)


@pytest.fixture
async def seeded(db):
    await seed(db)


async def test_get_report_detail(client, seeded):
    res = await client.get("/api/v1/reports/R-001", headers=WORKER)

    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "R-001"
    assert body["status"] == "reviewing"
    assert body["ai_status"] == "succeeded"
    assert body["location"] == "A동 / 생산 1구역"
    assert body["equipment"] == "펌프 P-02"
    assert body["reporter"] == {"id": 1, "name": "김현장"}
    assert body["assignee"] == {"id": 2, "name": "김관리"}
    assert body["times"]["submitted_at"] == "2026-11-30T10:20:00+09:00"
    assert body["times"]["ai_generated_at"] == "2026-11-30T10:21:00+09:00"
    assert body["photo"]["url"].startswith("/files/")
    assert body["latest_ai_report"]["version"] == 2
    assert len(body["info_responses"]) == 1


async def test_manager_can_view_any_report_in_site(client, seeded):
    res = await client.get("/api/v1/reports/R-003", headers=MANAGER)
    assert res.status_code == 200
    assert res.json()["assignee"] is None


async def test_worker_cannot_view_others_report(client, seeded):
    res = await client.get("/api/v1/reports/R-001", headers=OTHER_WORKER)
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"


async def test_report_not_found(client, seeded):
    res = await client.get("/api/v1/reports/R-999", headers=MANAGER)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"


async def test_requires_login(client, seeded):
    res = await client.get("/api/v1/reports/R-001")
    assert res.status_code == 401

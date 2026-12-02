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


# ── GET /reports 목록 ──────────────────────────────────────


def codes(res) -> list[str]:
    return [item["id"] for item in res.json()["items"]]


async def test_manager_lists_site_reports_newest_first(client, seeded):
    res = await client.get("/api/v1/reports", headers=MANAGER)

    assert res.status_code == 200
    body = res.json()
    assert codes(res) == ["R-001", "R-002", "R-003", "R-004"]
    assert (body["page"], body["size"], body["total"]) == (1, 10, 4)
    assert body["items"][0] == {
        "id": "R-001",
        "title": "배관 연결부 아래 액체 흔적",
        "status": "reviewing",
        "ai_status": "succeeded",
        "awaiting_info": False,
        "location": "A동 / 생산 1구역",
        "equipment": "펌프 P-02",
        "reporter": {"id": 1, "name": "김현장"},
        "created_at": "2026-11-30T10:20:00+09:00",
    }


async def test_worker_lists_only_own_reports(client, seeded):
    res = await client.get("/api/v1/reports", headers=WORKER)
    assert codes(res) == ["R-001", "R-002", "R-004"]

    res = await client.get("/api/v1/reports", headers=OTHER_WORKER)
    assert codes(res) == ["R-003"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"status": "reviewing"}, ["R-001", "R-002"]),
        ({"status": "done"}, ["R-004"]),
        ({"q": "지게차"}, ["R-003"]),  # 설비
        ({"q": "a동"}, ["R-001", "R-002"]),  # 위치, 대소문자 무시
        ({"q": "덮개"}, ["R-002"]),  # 제목
        ({"q": "100%"}, []),  # % 는 글자 그대로 찾는다
        ({"from": "2026-11-30", "to": "2026-11-30"}, ["R-001", "R-002"]),  # 날짜별 팝업
        ({"from": "2026-11-28"}, ["R-001", "R-002", "R-003"]),
        ({"to": "2026-11-29"}, ["R-003", "R-004"]),
        ({"status": "reviewing", "q": "펌프"}, ["R-001"]),
    ],
)
async def test_list_filters(client, seeded, params, expected):
    res = await client.get("/api/v1/reports", params=params, headers=MANAGER)

    assert res.status_code == 200
    assert codes(res) == expected
    assert res.json()["total"] == len(expected)


async def test_list_paging(client, seeded):
    res = await client.get("/api/v1/reports", params={"page": 2, "size": 3}, headers=MANAGER)

    assert codes(res) == ["R-004"]
    assert (res.json()["page"], res.json()["size"], res.json()["total"]) == (2, 3, 4)


async def test_list_empty_for_new_worker(client, seeded):
    """W11 등록한 제보가 없어요: 빈 배열"""
    res = await client.get("/api/v1/reports", params={"status": "done"}, headers=OTHER_WORKER)

    assert res.status_code == 200
    assert res.json()["items"] == [] and res.json()["total"] == 0


@pytest.mark.parametrize(
    "params",
    [
        {"status": "unknown"},
        {"page": 0},
        {"size": 101},
        {"from": "2026-11-30", "to": "2026-11-29"},
        {"from": "11/30"},
    ],
)
async def test_list_invalid_query(client, seeded, params):
    res = await client.get("/api/v1/reports", params=params, headers=MANAGER)

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_invalid_range_message(client, seeded):
    params = {"from": "2026-11-30", "to": "2026-11-29"}
    res = await client.get("/api/v1/reports", params=params, headers=MANAGER)

    assert res.json()["error"]["message"] == "from 은 to 보다 늦을 수 없습니다."


async def test_list_requires_login(client, seeded):
    res = await client.get("/api/v1/reports")
    assert res.status_code == 401

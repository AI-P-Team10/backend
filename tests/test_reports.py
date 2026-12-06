import pytest

from app.db.seed import SEED_PASSWORD_HASH, seed
from app.users.models import Site, User, UserRole

WORKER_ID = 1  # 김현장 (R-001, R-002, R-004 제보자)
MANAGER_ID = 2  # 김관리
OTHER_WORKER_ID = 3  # 이작업 (R-003 제보자)


@pytest.fixture
async def seeded(db):
    await seed(db)


async def test_get_report_detail(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "R-001"
    assert body["status"] == "reviewing"
    assert body["ai_status"] == "succeeded"
    assert body["ai_error"] is None
    assert body["location"] == "A동 / 생산 1구역"
    assert body["equipment"] == "펌프 P-02"
    assert body["reporter"] == {"id": 1, "name": "김현장"}
    assert body["assignee"] == {"id": 2, "name": "김관리"}
    assert body["times"]["submitted_at"] == "2026-11-30T10:20:00+09:00"
    assert body["times"]["ai_generated_at"] == "2026-11-30T10:21:00+09:00"
    assert body["photo"]["url"].startswith("/files/")
    assert body["latest_ai_report"]["version"] == 2
    assert len(body["info_responses"]) == 1


async def test_manager_can_view_any_report_in_site(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-003", headers=bearer_headers(MANAGER_ID))
    assert res.status_code == 200
    assert res.json()["assignee"] is None


async def test_worker_cannot_view_others_report(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001", headers=bearer_headers(OTHER_WORKER_ID))
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"


async def test_report_not_found(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-999", headers=bearer_headers(MANAGER_ID))
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"


async def test_requires_login(client, seeded):
    res = await client.get("/api/v1/reports/R-001")
    assert res.status_code == 401


# ── GET /reports/{id}/submission 제출 원본 ──────────────────


async def test_get_report_submission(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001/submission", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 200
    body = res.json()
    # R-001 은 원본 1장 + 추가 제출 1장. 추가 제출 사진은 들어가지 않는다
    assert len(body.pop("photos")) == 1
    assert body == {
        "report_id": "R-001",
        "submitted_at": "2026-11-30T10:20:00+09:00",
        "reporter": {"id": 1, "name": "김현장"},
        "location": "A동 / 생산 1구역",
        "equipment": "펌프 P-02",
        "description": "배관 연결부 아래에 액체가 고여요.",
    }


async def test_report_submission_photo_is_signed_url(bearer_headers, client, seeded):
    detail = (await client.get("/api/v1/reports/R-001", headers=bearer_headers(MANAGER_ID))).json()
    res = await client.get("/api/v1/reports/R-001/submission", headers=bearer_headers(MANAGER_ID))

    photo = res.json()["photos"][0]
    assert photo == detail["photo"]  # 대표 사진 = 원본 첫 장
    assert photo["url"].startswith(f"/files/{photo['id']}?exp=")


@pytest.mark.parametrize(
    ("user_id", "code", "status", "error"),
    [
        (OTHER_WORKER_ID, "R-001", 403, "FORBIDDEN"),
        (MANAGER_ID, "R-999", 404, "NOT_FOUND"),
        (None, "R-001", 401, "UNAUTHORIZED"),
    ],
)
async def test_report_submission_errors(
    bearer_headers, client, seeded, user_id, code, status, error
):
    res = await client.get(f"/api/v1/reports/{code}/submission", headers=bearer_headers(user_id))
    assert res.status_code == status
    assert res.json()["error"]["code"] == error


# ── GET /reports 목록 ──────────────────────────────────────


def codes(res) -> list[str]:
    return [item["id"] for item in res.json()["items"]]


async def test_manager_lists_site_reports_newest_first(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports", headers=bearer_headers(MANAGER_ID))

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


async def test_worker_lists_only_own_reports(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports", headers=bearer_headers(WORKER_ID))
    assert codes(res) == ["R-001", "R-002", "R-004"]

    res = await client.get("/api/v1/reports", headers=bearer_headers(OTHER_WORKER_ID))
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
async def test_list_filters(bearer_headers, client, seeded, params, expected):
    res = await client.get("/api/v1/reports", params=params, headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    assert codes(res) == expected
    assert res.json()["total"] == len(expected)


async def test_list_paging(bearer_headers, client, seeded):
    res = await client.get(
        "/api/v1/reports", params={"page": 2, "size": 3}, headers=bearer_headers(MANAGER_ID)
    )

    assert codes(res) == ["R-004"]
    assert (res.json()["page"], res.json()["size"], res.json()["total"]) == (2, 3, 4)


async def test_list_empty_for_new_worker(bearer_headers, client, seeded):
    """W11 등록한 제보가 없어요: 빈 배열"""
    res = await client.get(
        "/api/v1/reports", params={"status": "done"}, headers=bearer_headers(OTHER_WORKER_ID)
    )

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
async def test_list_invalid_query(bearer_headers, client, seeded, params):
    res = await client.get("/api/v1/reports", params=params, headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_list_invalid_range_message(bearer_headers, client, seeded):
    params = {"from": "2026-11-30", "to": "2026-11-29"}
    res = await client.get("/api/v1/reports", params=params, headers=bearer_headers(MANAGER_ID))

    assert res.json()["error"]["message"] == "from 은 to 보다 늦을 수 없습니다."


async def test_list_requires_login(client, seeded):
    res = await client.get("/api/v1/reports")
    assert res.status_code == 401


# ── GET /reports/{id}/timeline ─────────────────────────────


async def test_timeline_oldest_first_with_refs(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001/timeline", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 200
    items = res.json()["items"]
    assert [i["type"] for i in items] == [
        "SUBMITTED",
        "AI_REPORT_GENERATED",
        "ACKNOWLEDGED",
        "INFO_REQUESTED",
        "REPORT_REVISED",
        "INFO_SUBMITTED",
    ]
    submitted, generated, acknowledged, requested, revised, _ = items
    assert submitted == {
        "type": "SUBMITTED",
        "at": "2026-11-30T10:20:00+09:00",
        "title": "작업자 제보 보고서 제출",
        "detail": submitted["detail"],
        "actor": {"id": 1, "name": "김현장"},
        "ref": {"kind": "submission", "id": None, "version": None},
    }
    assert "A동 / 펌프 P-02" in submitted["detail"]
    # AI 보고서는 version 으로, 나머지는 id 로 모달을 연다
    assert generated["actor"] is None
    assert generated["ref"] == {"kind": "ai_report", "id": None, "version": 1}
    assert revised["ref"] == {"kind": "ai_report", "id": None, "version": 2}
    assert requested["title"] == "추가 사진 요청"
    assert requested["ref"]["kind"] == "info_request" and requested["ref"]["id"]
    assert acknowledged["ref"] is None
    assert acknowledged["actor"] == {"id": 2, "name": "김관리"}


async def test_timeline_completed_report(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-004/timeline", headers=bearer_headers(MANAGER_ID))

    items = res.json()["items"]
    assert items[-1]["type"] == "COMPLETED"
    assert items[-2]["ref"]["kind"] == "action"


async def test_timeline_permissions(bearer_headers, client, seeded):
    other = await client.get(
        "/api/v1/reports/R-001/timeline", headers=bearer_headers(OTHER_WORKER_ID)
    )
    missing = await client.get("/api/v1/reports/R-999/timeline", headers=bearer_headers(MANAGER_ID))
    anonymous = await client.get("/api/v1/reports/R-001/timeline")

    assert other.status_code == 403
    assert missing.status_code == 404
    assert anonymous.status_code == 401


# ── POST /reports/{id}/acknowledge ─────────────────────────


async def test_acknowledge_unreviewed_report(bearer_headers, client, seeded):
    res = await client.post("/api/v1/reports/R-003/acknowledge", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    body = res.json()
    assert body["id"] == "R-003"
    assert body["status"] == "reviewing"
    assert body["acknowledged_at"].endswith("+09:00")

    detail = (await client.get("/api/v1/reports/R-003", headers=bearer_headers(MANAGER_ID))).json()
    assert detail["status"] == "reviewing"
    assert detail["times"]["acknowledged_at"] == body["acknowledged_at"]
    timeline = (
        await client.get("/api/v1/reports/R-003/timeline", headers=bearer_headers(MANAGER_ID))
    ).json()
    last = timeline["items"][-1]
    assert last["type"] == "ACKNOWLEDGED"
    assert last["actor"] == {"id": 2, "name": "김관리"}


async def test_acknowledge_twice_records_once(bearer_headers, client, seeded):
    first = await client.post(
        "/api/v1/reports/R-003/acknowledge", headers=bearer_headers(MANAGER_ID)
    )
    second = await client.post(
        "/api/v1/reports/R-003/acknowledge", headers=bearer_headers(MANAGER_ID)
    )

    assert second.status_code == 200
    assert second.json() == first.json()
    timeline = (
        await client.get("/api/v1/reports/R-003/timeline", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert [i["type"] for i in timeline["items"]].count("ACKNOWLEDGED") == 1


@pytest.mark.parametrize(("code", "status"), [("R-002", "reviewing"), ("R-004", "done")])
async def test_acknowledge_already_acknowledged_keeps_state(
    bearer_headers, client, seeded, code, status
):
    """이미 확인된 제보(완료 포함)는 바꾸지 않고 200. 상세를 열 때마다 호출해도 된다."""
    before = await client.get(
        f"/api/v1/reports/{code}/timeline", headers=bearer_headers(MANAGER_ID)
    )
    res = await client.post(
        f"/api/v1/reports/{code}/acknowledge", headers=bearer_headers(MANAGER_ID)
    )
    after = await client.get(f"/api/v1/reports/{code}/timeline", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    assert res.json()["status"] == status
    assert res.json()["acknowledged_at"] is not None
    assert after.json() == before.json()


async def test_acknowledge_permissions(bearer_headers, client, seeded, db):
    other_site = Site(name="B 사업장")
    db.add(other_site)
    await db.flush()
    other_manager = User(
        site_id=other_site.id, email="manager@b-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="박관리", role=UserRole.MANAGER,
    )  # fmt: skip
    db.add(other_manager)
    await db.flush()

    url = "/api/v1/reports/R-003/acknowledge"
    worker = await client.post(
        url, headers=bearer_headers(OTHER_WORKER_ID)
    )  # 본인 제보여도 작업자는 불가
    other = await client.post(url, headers=bearer_headers(other_manager.id))
    missing = await client.post(
        "/api/v1/reports/R-999/acknowledge", headers=bearer_headers(MANAGER_ID)
    )
    anonymous = await client.post(url)

    assert worker.status_code == 403
    assert other.status_code == 403
    assert other.json()["error"]["message"] == "다른 사업장의 제보입니다."
    assert missing.status_code == 404
    assert anonymous.status_code == 401
    detail = (await client.get("/api/v1/reports/R-003", headers=bearer_headers(MANAGER_ID))).json()
    assert detail["status"] == "unreviewed"

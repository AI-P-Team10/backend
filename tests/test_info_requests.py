import pytest
from sqlalchemy import select

from app.db.seed import seed
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.info_requests.service import close_open_requests
from app.reports.models import Report

WORKER_ID = 1  # 김현장 (R-001, R-002, R-004 제보자)
MANAGER_ID = 2  # 김관리
OTHER_WORKER_ID = 3  # 이작업 (R-003 제보자)

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100
MESSAGE = "펌프 번호가 보이게 다시 찍어 주세요."


@pytest.fixture
async def seeded(db):
    await seed(db)


async def upload(bearer_headers, client, user_id=WORKER_ID) -> int:
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(user_id),
        files={"file": ("photo.jpg", JPEG, "image/jpeg")},
    )
    return res.json()["id"]


async def request_info(bearer_headers, client, code="R-002", message=MESSAGE):
    return await client.post(
        f"/api/v1/reports/{code}/info-requests",
        headers=bearer_headers(MANAGER_ID),
        json={"message": message},
    )


async def last_event(bearer_headers, client, code: str) -> dict:
    res = await client.get(f"/api/v1/reports/{code}/timeline", headers=bearer_headers(MANAGER_ID))
    return res.json()["items"][-1]


# ── POST /reports/{id}/info-requests 요청 보내기 ─────────────


async def test_create_info_request(bearer_headers, client, seeded):
    res = await request_info(bearer_headers, client, message=f"  {MESSAGE}  ")

    assert res.status_code == 201
    body = res.json()
    assert body["report_id"] == "R-002"
    assert body["status"] == "open"
    assert body["created_at"].endswith("+09:00")

    detail = (await client.get("/api/v1/reports/R-002", headers=bearer_headers(WORKER_ID))).json()
    assert detail["awaiting_info"] is True
    event = await last_event(bearer_headers, client, "R-002")
    assert event["type"] == "INFO_REQUESTED"
    assert event["detail"] == MESSAGE  # 앞뒤 공백은 지운다
    assert event["actor"] == {"id": 2, "name": "김관리"}
    assert event["ref"] == {"kind": "info_request", "id": body["id"], "version": None}

    # 제보한 작업자가 요청을 본다
    req = await client.get(f"/api/v1/info-requests/{body['id']}", headers=bearer_headers(WORKER_ID))
    assert req.status_code == 200
    assert req.json() | {"created_at": None} == {
        "id": body["id"],
        "report_id": "R-002",
        "message": MESSAGE,
        "status": "open",
        "requested_by": {"id": 2, "name": "김관리"},
        "created_at": None,
        "answered_at": None,
        "response_id": None,
    }


async def test_long_message_is_clipped_in_timeline(bearer_headers, client, seeded):
    # 타임라인 detail 은 500자 컬럼. 1000자 메시지도 저장되고, 전체 글은 요청 보기에서 본다
    message = "가" * 1000
    res = await request_info(bearer_headers, client, message=message)

    assert res.status_code == 201
    event = await last_event(bearer_headers, client, "R-002")
    assert len(event["detail"]) == 500
    assert event["detail"].endswith("…")
    req = await client.get(
        f"/api/v1/info-requests/{res.json()['id']}", headers=bearer_headers(MANAGER_ID)
    )
    assert req.json()["message"] == message


async def test_cannot_request_twice_before_answer(bearer_headers, client, seeded):
    assert (await request_info(bearer_headers, client)).status_code == 201

    res = await request_info(bearer_headers, client)

    assert res.status_code == 409
    assert res.json()["error"] == {
        "code": "INVALID_STATE",
        "message": "작업자가 아직 답변하지 않은 추가 정보 요청이 있습니다.",
    }


async def test_can_request_again_after_answer(bearer_headers, client, seeded):
    # R-001 의 요청은 시드에서 이미 답변됨
    assert (await request_info(bearer_headers, client, "R-001")).status_code == 201


@pytest.mark.parametrize(
    ("user_id", "code", "json", "status", "error"),
    [
        (MANAGER_ID, "R-004", {"message": MESSAGE}, 409, "INVALID_STATE"),  # 완료된 제보
        (WORKER_ID, "R-002", {"message": MESSAGE}, 403, "FORBIDDEN"),  # 작업자
        (MANAGER_ID, "R-999", {"message": MESSAGE}, 404, "NOT_FOUND"),
        (MANAGER_ID, "R-002", {"message": "   "}, 400, "VALIDATION_ERROR"),
        (MANAGER_ID, "R-002", {"message": "가" * 1001}, 400, "VALIDATION_ERROR"),
        (MANAGER_ID, "R-002", {}, 400, "VALIDATION_ERROR"),
        (None, "R-002", {"message": MESSAGE}, 401, "UNAUTHORIZED"),
    ],
)
async def test_create_info_request_errors(
    bearer_headers, client, seeded, user_id, code, json, status, error
):
    res = await client.post(
        f"/api/v1/reports/{code}/info-requests", headers=bearer_headers(user_id), json=json
    )
    assert res.status_code == status
    assert res.json()["error"]["code"] == error


# ── GET /info-requests/{id} 요청 보기 ───────────────────────


async def test_get_answered_info_request(bearer_headers, client, seeded):
    res = await client.get("/api/v1/info-requests/1", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    body = res.json()
    assert body["report_id"] == "R-001"
    assert body["status"] == "answered"
    assert body["created_at"] == "2026-11-30T10:40:00+09:00"
    assert body["answered_at"] == "2026-11-30T10:55:00+09:00"
    assert body["response_id"] == 1


@pytest.mark.parametrize(
    ("user_id", "request_id", "status"),
    [(OTHER_WORKER_ID, 1, 403), (MANAGER_ID, 999, 404), (None, 1, 401)],
)
async def test_get_info_request_errors(bearer_headers, client, seeded, user_id, request_id, status):
    res = await client.get(f"/api/v1/info-requests/{request_id}", headers=bearer_headers(user_id))
    assert res.status_code == status


# ── POST /info-requests/{id}/responses 답변 보내기 ───────────


async def test_answer_info_request(bearer_headers, client, seeded):
    request_id = (await request_info(bearer_headers, client)).json()["id"]
    photo1, photo2 = await upload(bearer_headers, client), await upload(bearer_headers, client)

    res = await client.post(
        f"/api/v1/info-requests/{request_id}/responses",
        headers=bearer_headers(WORKER_ID),
        json={"file_ids": [photo2, photo1], "description": "펌프 번호 보이게 찍었어요."},
    )

    assert res.status_code == 201
    body = res.json()
    assert body["info_request_id"] == request_id
    assert body["created_at"].endswith("+09:00")

    req = (
        await client.get(f"/api/v1/info-requests/{request_id}", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert req["status"] == "answered"
    assert req["answered_at"] is not None
    assert req["response_id"] == body["id"]

    detail = (await client.get("/api/v1/reports/R-002", headers=bearer_headers(MANAGER_ID))).json()
    assert detail["awaiting_info"] is False
    assert [r["id"] for r in detail["info_responses"]] == [body["id"]]

    event = await last_event(bearer_headers, client, "R-002")
    assert event["type"] == "INFO_SUBMITTED"
    assert event["detail"] == "사진 2장 첨부"
    assert event["actor"] == {"id": 1, "name": "김현장"}
    assert event["ref"] == {"kind": "info_response", "id": body["id"], "version": None}

    # 추가 제출 사진은 보낸 순서대로, 제출 원본에는 들어가지 않는다
    response = (
        await client.get(f"/api/v1/info-responses/{body['id']}", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert [p["id"] for p in response["photos"]] == [photo2, photo1]
    submission = (
        await client.get("/api/v1/reports/R-002/submission", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert {photo1, photo2}.isdisjoint(p["id"] for p in submission["photos"])


async def test_answer_with_description_only(bearer_headers, client, seeded):
    request_id = (await request_info(bearer_headers, client)).json()["id"]

    res = await client.post(
        f"/api/v1/info-requests/{request_id}/responses",
        headers=bearer_headers(WORKER_ID),
        json={"description": "누수 지점은 펌프 오른쪽 아래예요."},
    )

    assert res.status_code == 201
    assert (await last_event(bearer_headers, client, "R-002"))["detail"] == "설명만 제출"
    response = await client.get(
        f"/api/v1/info-responses/{res.json()['id']}", headers=bearer_headers(WORKER_ID)
    )
    assert response.json()["photos"] == []


async def test_cannot_answer_twice(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/info-requests/1/responses",
        headers=bearer_headers(WORKER_ID),
        json={"description": "다시 보내요."},
    )
    assert res.status_code == 409
    assert res.json()["error"]["message"] == "이미 답변한 요청입니다."


async def test_answer_rejects_others_photo(bearer_headers, client, seeded):
    request_id = (await request_info(bearer_headers, client)).json()["id"]
    photo = await upload(bearer_headers, client, OTHER_WORKER_ID)

    res = await client.post(
        f"/api/v1/info-requests/{request_id}/responses",
        headers=bearer_headers(WORKER_ID),
        json={"file_ids": [photo]},
    )

    assert res.status_code == 400
    # 실패하면 요청은 그대로 열려 있다
    req = (
        await client.get(f"/api/v1/info-requests/{request_id}", headers=bearer_headers(WORKER_ID))
    ).json()
    assert req["status"] == "open"


@pytest.mark.parametrize(
    ("user_id", "json", "status", "error"),
    [
        (OTHER_WORKER_ID, {"description": "답변"}, 403, "FORBIDDEN"),  # 남의 제보
        (MANAGER_ID, {"description": "답변"}, 403, "FORBIDDEN"),  # 관리자
        (WORKER_ID, {}, 400, "VALIDATION_ERROR"),  # 사진·설명 둘 다 없음
        (WORKER_ID, {"file_ids": [], "description": "  "}, 400, "VALIDATION_ERROR"),
        (WORKER_ID, {"file_ids": [1, 2, 3, 4, 5, 6]}, 400, "VALIDATION_ERROR"),
        (None, {"description": "답변"}, 401, "UNAUTHORIZED"),
    ],
)
async def test_answer_errors(bearer_headers, client, seeded, user_id, json, status, error):
    request_id = (await request_info(bearer_headers, client)).json()["id"]
    res = await client.post(
        f"/api/v1/info-requests/{request_id}/responses", headers=bearer_headers(user_id), json=json
    )
    assert res.status_code == status
    assert res.json()["error"]["code"] == error


async def test_answer_unknown_request(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/info-requests/999/responses",
        headers=bearer_headers(WORKER_ID),
        json={"description": "답변"},
    )
    assert res.status_code == 404


# ── GET /info-responses/{id} 추가 제출 내용 ─────────────────


async def test_get_info_response(bearer_headers, client, seeded):
    res = await client.get("/api/v1/info-responses/1", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 200
    body = res.json()
    assert len(body.pop("photos")) == 1
    assert body == {
        "id": 1,
        "report_id": "R-001",
        "info_request": {
            "id": 1,
            "message": "배관 전체와 펌프 번호가 보이도록 촬영한 사진을 추가해주세요.",
        },
        "submitted_by": {"id": 1, "name": "김현장"},
        "created_at": "2026-11-30T10:55:00+09:00",
        "description": "배관과 설비 번호가 함께 보이는 사진을 추가했어요.",
    }


@pytest.mark.parametrize(
    ("user_id", "response_id", "status"),
    [(OTHER_WORKER_ID, 1, 403), (MANAGER_ID, 999, 404), (None, 1, 401)],
)
async def test_get_info_response_errors(
    bearer_headers, client, seeded, user_id, response_id, status
):
    res = await client.get(f"/api/v1/info-responses/{response_id}", headers=bearer_headers(user_id))
    assert res.status_code == status


# ── close_open_requests (조치 완료에서 호출) ─────────────────


async def test_close_open_requests(bearer_headers, client, db, seeded):
    request_id = (await request_info(bearer_headers, client)).json()["id"]
    report = await db.scalar(select(Report).where(Report.code == "R-002"))

    closed = await close_open_requests(db, report)
    await db.commit()

    assert closed == 1
    assert (await db.get(InfoRequest, request_id)).status == InfoRequestStatus.CLOSED
    detail = (await client.get("/api/v1/reports/R-002", headers=bearer_headers(WORKER_ID))).json()
    assert detail["awaiting_info"] is False
    req = (
        await client.get(f"/api/v1/info-requests/{request_id}", headers=bearer_headers(WORKER_ID))
    ).json()
    assert req["status"] == "closed"
    assert req["answered_at"] is None

    # 닫힌 요청에는 답변할 수 없고, 새 요청은 보낼 수 있다
    res = await client.post(
        f"/api/v1/info-requests/{request_id}/responses",
        headers=bearer_headers(WORKER_ID),
        json={"description": "다시 찍었습니다."},
    )
    assert res.status_code == 409
    assert res.json()["error"]["message"] == "닫힌 요청입니다."
    assert (await request_info(bearer_headers, client)).status_code == 201


async def test_close_open_requests_keeps_answered(db, seeded):
    # R-001 의 요청은 시드에서 이미 답변됨 → 그대로 둔다
    report = await db.scalar(select(Report).where(Report.code == "R-001"))

    assert await close_open_requests(db, report) == 0
    assert (await db.get(InfoRequest, 1)).status == InfoRequestStatus.ANSWERED
    assert report.awaiting_info is False

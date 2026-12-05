import re

import pytest
from sqlalchemy import select

from app.db.seed import seed
from app.files.models import File, FileKind
from app.reports.models import Report
from app.timeline.models import EventType, TimelineEvent
from app.users.models import User, UserRole

WORKER = {"X-User-Id": "1"}  # 김현장
MANAGER = {"X-User-Id": "2"}  # 김관리
OTHER_WORKER = {"X-User-Id": "3"}  # 이작업

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100


@pytest.fixture
async def seeded(db):
    await seed(db)


async def upload(client, headers=WORKER) -> int:
    res = await client.post(
        "/api/v1/files", headers=headers, files={"file": ("photo.jpg", JPEG, "image/jpeg")}
    )
    return res.json()["id"]


def body(file_ids: list[int], **overrides) -> dict:
    return {
        "file_ids": file_ids,
        "location": "A동 / 생산 1구역",
        "equipment": "펌프 P-02",
        "description": "배관 연결부 아래에 액체가 고여요.",
    } | overrides


async def test_create_report(client, db, seeded):
    photo1, photo2 = await upload(client), await upload(client)

    res = await client.post("/api/v1/reports", headers=WORKER, json=body([photo2, photo1]))

    assert res.status_code == 201
    data = res.json()
    assert re.fullmatch(r"R-\d{3,}", data["id"])
    assert data["status"] == "unreviewed"
    assert data["ai_status"] == "pending"
    assert data["created_at"].endswith("+09:00")

    report = await db.scalar(select(Report).where(Report.code == data["id"]))
    assert report.code == f"R-{report.id:03d}"
    assert report.reporter_id == 1
    assert report.location_text == "A동 / 생산 1구역"
    assert report.submitted_at is not None

    # 사진은 보낸 순서대로 원본으로 연결된다
    files = (
        await db.scalars(select(File).where(File.report_id == report.id).order_by(File.sort_order))
    ).all()
    assert [f.id for f in files] == [photo2, photo1]
    assert {f.kind for f in files} == {FileKind.ORIGINAL}

    event = await db.scalar(select(TimelineEvent).where(TimelineEvent.report_id == report.id))
    assert event.type == EventType.SUBMITTED
    assert event.detail == "A동 / 생산 1구역 / 펌프 P-02 · 사진 2장 첨부"


async def test_created_report_is_viewable(client, seeded):
    photo = await upload(client)
    code = (await client.post("/api/v1/reports", headers=WORKER, json=body([photo]))).json()["id"]

    detail = await client.get(f"/api/v1/reports/{code}", headers=WORKER)

    assert detail.status_code == 200
    assert detail.json()["photo"]["id"] == photo


async def test_created_report_submission_keeps_photo_order(client, seeded):
    photo1, photo2, photo3 = await upload(client), await upload(client), await upload(client)
    sent = [photo3, photo1, photo2]
    code = (await client.post("/api/v1/reports", headers=WORKER, json=body(sent))).json()["id"]

    res = await client.get(f"/api/v1/reports/{code}/submission", headers=MANAGER)

    assert res.status_code == 200
    assert [p["id"] for p in res.json()["photos"]] == sent


async def test_equipment_is_optional(client, db, seeded):
    photo = await upload(client)

    res = await client.post("/api/v1/reports", headers=WORKER, json=body([photo], equipment=None))

    assert res.status_code == 201


async def test_duplicate_file_ids_counted_once(client, db, seeded):
    photo = await upload(client)

    res = await client.post("/api/v1/reports", headers=WORKER, json=body([photo, photo]))

    assert res.status_code == 201
    count = len((await db.scalars(select(File).where(File.id == photo))).all())
    assert count == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"file_ids": []},  # 사진 최소 1장
        {"file_ids": [1, 2, 3, 4, 5, 6]},  # 최대 5장
        {"location": "   "},  # 공백만
        {"description": ""},
    ],
)
async def test_invalid_body(client, seeded, overrides):
    res = await client.post("/api/v1/reports", headers=WORKER, json=body([1]) | overrides)

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_cannot_use_others_photo(client, seeded):
    photo = await upload(client, OTHER_WORKER)

    res = await client.post("/api/v1/reports", headers=WORKER, json=body([photo]))

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_cannot_reuse_attached_photo(client, seeded):
    photo = await upload(client)
    await client.post("/api/v1/reports", headers=WORKER, json=body([photo]))

    res = await client.post("/api/v1/reports", headers=WORKER, json=body([photo]))

    assert res.status_code == 400


async def test_unknown_photo(client, seeded):
    res = await client.post("/api/v1/reports", headers=WORKER, json=body([99999]))

    assert res.status_code == 400


async def test_failed_request_leaves_no_report(client, db, seeded):
    before = len((await db.scalars(select(Report))).all())
    photo = await upload(client)

    await client.post("/api/v1/reports", headers=WORKER, json=body([photo, 99999]))

    assert len((await db.scalars(select(Report))).all()) == before
    assert (await db.get(File, photo)).report_id is None


async def test_manager_cannot_submit(client, seeded):
    photo = await upload(client, MANAGER)

    res = await client.post("/api/v1/reports", headers=MANAGER, json=body([photo]))

    assert res.status_code == 403


async def test_requires_login(client, seeded):
    res = await client.post("/api/v1/reports", json=body([1]))

    assert res.status_code == 401


def test_draft_title_until_ai_report():
    from app.reports.service import _draft_title

    first = "배관 연결부 아래에 액체가 고여요."
    assert _draft_title(f"{first}\n계속 고임") == first
    assert _draft_title("가" * 40) == "가" * 30 + "…"


async def test_user_without_site_cannot_submit(client, db, seeded):
    """사업장이 없는 계정이 제출하면 500(NOT NULL 위반) 대신 403 과 안내 메시지."""
    no_site = User(
        email="nosite@a-site.kr", password_hash="-", name="소속없음", role=UserRole.WORKER
    )
    db.add(no_site)
    await db.commit()
    headers = {"X-User-Id": str(no_site.id)}

    res = await client.post(
        "/api/v1/reports", headers=headers, json=body([await upload(client, headers)])
    )

    assert res.status_code == 403
    assert "소속 사업장" in res.json()["error"]["message"]

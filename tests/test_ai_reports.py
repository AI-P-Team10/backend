"""AI 보고서 조회 API (생성은 test_ai_generation.py)."""

import pytest
from sqlalchemy import select

from app.ai_reports import service as ai_service
from app.db.seed import SEED_PASSWORD_HASH, seed
from app.reports.models import AiStatus, Report
from app.timeline.models import EventType, TimelineEvent
from app.users.models import Site, User, UserRole
from tests.test_report_create import body, upload

WORKER_ID = 1  # 김현장 (R-001, R-002, R-004 제보자)
MANAGER_ID = 2  # 김관리
OTHER_WORKER_ID = 3  # 이작업 (R-003 제보자)


@pytest.fixture
async def seeded(db):
    await seed(db)


async def other_site_manager(db) -> int:
    site = Site(name="B 사업장")
    db.add(site)
    await db.flush()
    manager = User(
        site_id=site.id, email="manager@b-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="박관리", role=UserRole.MANAGER,
    )  # fmt: skip
    db.add(manager)
    await db.flush()
    return manager.id


async def submit(bearer_headers, client) -> str:
    """작업자 제보 제출 → 제보 코드. AI 생성은 FakeGenerator 가 바로 끝낸다."""
    file_id = await upload(bearer_headers, client)
    res = await client.post(
        "/api/v1/reports", headers=bearer_headers(WORKER_ID), json=body([file_id])
    )
    return res.json()["id"]


# ── GET /reports/{id}/ai-reports ───────────────────────────


async def test_list_versions(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    assert res.json() == {
        "items": [
            {
                "version": 1,
                "source": "ai",
                "based_on_version": None,
                "model": "qwen3-vl:8b-instruct",
                "created_by": None,
                "created_at": "2026-11-30T10:21:00+09:00",
            },
            {
                "version": 2,
                "source": "manager_edit",
                "based_on_version": 1,
                "model": None,
                "created_by": {"id": 2, "name": "김관리"},
                "created_at": "2026-11-30T10:50:00+09:00",
            },
        ]
    }


async def test_list_versions_empty_when_generation_failed(
    bearer_headers, client, generator, seeded
):
    generator.error = "VLM 응답 시간 초과 (180초)"
    code = await submit(bearer_headers, client)

    res = await client.get(f"/api/v1/reports/{code}/ai-reports", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    assert res.json() == {"items": []}


async def test_list_versions_after_generation(bearer_headers, client, seeded):
    code = await submit(bearer_headers, client)

    res = await client.get(f"/api/v1/reports/{code}/ai-reports", headers=bearer_headers(MANAGER_ID))
    items = res.json()["items"]

    assert [(i["version"], i["source"]) for i in items] == [(1, "ai")]


async def test_list_versions_permissions(bearer_headers, client, db, seeded):
    other_manager = await other_site_manager(db)
    url = "/api/v1/reports/R-001/ai-reports"

    worker = await client.get(url, headers=bearer_headers(WORKER_ID))  # 본인 제보여도 작업자는 불가
    other = await client.get(url, headers=bearer_headers(other_manager))
    missing = await client.get(
        "/api/v1/reports/R-999/ai-reports", headers=bearer_headers(MANAGER_ID)
    )
    anonymous = await client.get(url)

    assert worker.status_code == 403
    assert other.status_code == 403
    assert other.json()["error"]["message"] == "다른 사업장의 제보입니다."
    assert missing.status_code == 404
    assert anonymous.status_code == 401


# ── GET /reports/{id}/ai-reports/{version} ─────────────────


async def test_get_ai_generated_version(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports/1", headers=bearer_headers(MANAGER_ID))

    assert res.status_code == 200
    body = res.json()
    assert body["report_id"] == "R-001"
    assert body["version"] == 1
    assert body["source"] == "ai"
    assert body["model"] == "qwen3-vl:8b-instruct"
    assert body["created_by"] is None
    assert body["created_at"] == "2026-11-30T10:21:00+09:00"
    assert body["photo"]["url"].startswith(f"/files/{body['photo']['id']}?exp=")
    content = body["content"]
    assert content["title"] == "배관 연결부 하부 액체 누출 의심"
    assert content["accident_type"] == "화학물질 누출·접촉"
    assert content["observations"][0] == {
        "text": "배관 연결부 아래 바닥에 액체로 보이는 흔적이 있음",
        "source": "photo",
        "certainty": "confirmed",
    }
    assert content["hazards"][0]["category"] == "machine"
    # 위험성 수준은 저장값이 아니라 가능성 × 중대성으로 서버가 계산한다 (중 × 중 = 중)
    assert content["risk"]["likelihood"] == "medium"
    assert content["risk"]["severity"] == "medium"
    assert content["risk"]["level"] == "medium"
    assert content["photo_matches"] is True
    assert content["photo_summary"]


async def test_get_manager_edited_version(bearer_headers, client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports/2", headers=bearer_headers(MANAGER_ID))

    body = res.json()
    assert body["source"] == "manager_edit"
    assert body["based_on_version"] == 1
    assert body["model"] is None
    assert body["created_by"] == {"id": 2, "name": "김관리"}
    assert body["content"]["title"] == "배관 연결부 주변 액체 누출 의심"


async def test_worker_can_view_own_report_version(bearer_headers, client, seeded):
    """모바일 AI 보고서 모달, 타임라인 ref 로 작업자도 본인 제보의 보고서를 연다."""
    res = await client.get("/api/v1/reports/R-002/ai-reports/1", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 200
    # 중 × 상 = 상
    assert res.json()["content"]["risk"]["level"] == "high"


async def test_get_generated_version_after_submit(bearer_headers, client, generator, seeded):
    code = await submit(bearer_headers, client)

    res = await client.get(
        f"/api/v1/reports/{code}/ai-reports/1", headers=bearer_headers(WORKER_ID)
    )

    assert res.status_code == 200
    assert res.json()["model"] == generator.model_name
    assert res.json()["photo"] is not None


async def test_get_version_not_found(bearer_headers, client, seeded):
    missing_version = await client.get(
        "/api/v1/reports/R-002/ai-reports/2", headers=bearer_headers(MANAGER_ID)
    )
    missing_report = await client.get(
        "/api/v1/reports/R-999/ai-reports/1", headers=bearer_headers(MANAGER_ID)
    )
    bad_version = await client.get(
        "/api/v1/reports/R-002/ai-reports/abc", headers=bearer_headers(MANAGER_ID)
    )

    assert missing_version.status_code == 404
    assert missing_version.json()["error"]["message"] == "AI 보고서를 찾을 수 없습니다 (v2)."
    assert missing_report.status_code == 404
    assert bad_version.status_code == 400


async def test_get_version_permissions(bearer_headers, client, db, seeded):
    other_manager = await other_site_manager(db)
    url = "/api/v1/reports/R-001/ai-reports/1"

    other_worker = await client.get(url, headers=bearer_headers(OTHER_WORKER_ID))  # 남의 제보
    other = await client.get(url, headers=bearer_headers(other_manager))
    anonymous = await client.get(url)

    assert other_worker.status_code == 403
    assert other_worker.json()["error"]["message"] == "본인이 등록한 제보만 볼 수 있습니다."
    assert other.status_code == 403
    assert anonymous.status_code == 401


# ── POST /reports/{id}/ai-reports/{version}/revisions ──────


async def edited_content(bearer_headers, client, code: str = "R-002", version: int = 1) -> dict:
    """화면처럼 GET 으로 받은 본문을 고쳐서 보낸다 (risk.level 도 그대로 들어 있음)."""
    res = await client.get(
        f"/api/v1/reports/{code}/ai-reports/{version}", headers=bearer_headers(MANAGER_ID)
    )
    content = res.json()["content"]
    content["title"] = "절단기 보호 덮개 이탈 확인"
    content["check_items"] = ["보호 덮개 고정 볼트 상태", "인터록 작동 여부"]
    content["risk"] |= {"likelihood": "low", "severity": "low", "level": "high"}
    return content


async def test_create_revision(bearer_headers, client, db, seeded):
    content = await edited_content(bearer_headers, client)

    res = await client.post(
        "/api/v1/reports/R-002/ai-reports/1/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )

    assert res.status_code == 201
    created = res.json()
    assert created["version"] == 2
    assert created["source"] == "manager_edit"
    assert created["based_on_version"] == 1
    assert created["model"] is None
    assert created["created_by"] == {"id": 2, "name": "김관리"}
    assert created["created_at"].endswith("+09:00")

    saved = (
        await client.get("/api/v1/reports/R-002/ai-reports/2", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert saved["content"]["title"] == "절단기 보호 덮개 이탈 확인"
    assert saved["content"]["check_items"] == ["보호 덮개 고정 볼트 상태", "인터록 작동 여부"]
    # 클라이언트가 보낸 level(high)이 아니라 하 × 하 = 하
    assert saved["content"]["risk"]["level"] == "low"

    # 원래 버전은 그대로
    original = (
        await client.get("/api/v1/reports/R-002/ai-reports/1", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert original["content"]["title"] != "절단기 보호 덮개 이탈 확인"

    detail = (await client.get("/api/v1/reports/R-002", headers=bearer_headers(MANAGER_ID))).json()
    assert detail["title"] == "절단기 보호 덮개 이탈 확인"
    assert detail["latest_ai_report"]["version"] == 2

    timeline = (
        await client.get("/api/v1/reports/R-002/timeline", headers=bearer_headers(MANAGER_ID))
    ).json()
    last = timeline["items"][-1]
    assert last["type"] == "REPORT_REVISED"
    assert last["actor"] == {"id": 2, "name": "김관리"}
    assert last["ref"]["kind"] == "ai_report"
    assert last["ref"]["version"] == 2


async def test_revision_based_on_older_version(bearer_headers, client, seeded):
    """R-001 은 v2 까지 있다. v1 을 기준으로 고쳐도 다음 번호(v3)가 된다."""
    content = await edited_content(bearer_headers, client, "R-001", 1)

    res = await client.post(
        "/api/v1/reports/R-001/ai-reports/1/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )

    assert res.status_code == 201
    assert (res.json()["version"], res.json()["based_on_version"]) == (3, 1)


async def test_revision_validation(bearer_headers, client, seeded):
    content = await edited_content(bearer_headers, client)
    url = "/api/v1/reports/R-002/ai-reports/1/revisions"

    no_items = await client.post(
        url, headers=bearer_headers(MANAGER_ID), json={"content": content | {"check_items": []}}
    )
    bad_level = await client.post(
        url,
        headers=bearer_headers(MANAGER_ID),
        json={"content": content | {"risk": content["risk"] | {"severity": "very_high"}}},
    )
    missing = await client.post(url, headers=bearer_headers(MANAGER_ID), json={})

    assert no_items.status_code == 400
    assert no_items.json()["error"]["code"] == "VALIDATION_ERROR"
    assert bad_level.status_code == 400
    assert missing.status_code == 400


async def test_revision_not_found(bearer_headers, client, seeded):
    content = await edited_content(bearer_headers, client)

    no_version = await client.post(
        "/api/v1/reports/R-002/ai-reports/5/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )
    no_report = await client.post(
        "/api/v1/reports/R-999/ai-reports/1/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )

    assert no_version.status_code == 404
    assert no_version.json()["error"]["message"] == "AI 보고서를 찾을 수 없습니다 (v5)."
    assert no_report.status_code == 404


async def test_revision_invalid_state(bearer_headers, client, db, seeded):
    content = await edited_content(bearer_headers, client)
    r3 = await db.scalar(select(Report).where(Report.code == "R-003"))
    r3.ai_status = AiStatus.PENDING  # 다시 생성 중
    await db.flush()

    done = await client.post(
        "/api/v1/reports/R-004/ai-reports/1/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )
    pending = await client.post(
        "/api/v1/reports/R-003/ai-reports/1/revisions",
        headers=bearer_headers(MANAGER_ID),
        json={"content": content},
    )

    assert done.status_code == 409
    assert done.json()["error"]["message"] == "조치가 완료된 제보는 보고서를 수정할 수 없습니다."
    assert pending.status_code == 409
    assert pending.json()["error"]["code"] == "INVALID_STATE"
    events = await db.scalars(
        select(TimelineEvent).where(TimelineEvent.type == EventType.REPORT_REVISED)
    )
    assert len(events.all()) == 1  # 시드의 R-001 v2 뿐


async def test_revision_permissions(bearer_headers, client, db, seeded):
    content = await edited_content(bearer_headers, client)
    other_manager = await other_site_manager(db)
    url = "/api/v1/reports/R-002/ai-reports/1/revisions"

    worker = await client.post(
        url, headers=bearer_headers(WORKER_ID), json={"content": content}
    )  # 본인 제보여도
    other = await client.post(url, headers=bearer_headers(other_manager), json={"content": content})
    anonymous = await client.post(url, json={"content": content})

    assert worker.status_code == 403
    assert other.status_code == 403
    assert other.json()["error"]["message"] == "다른 사업장의 제보입니다."
    assert anonymous.status_code == 401


# ── POST /reports/{id}/ai-reports/regenerate ───────────────
# 테스트 클라이언트는 백그라운드 작업까지 끝난 뒤 응답을 돌려준다


async def regenerate(bearer_headers, client, code: str, user_id=MANAGER_ID):
    return await client.post(
        f"/api/v1/reports/{code}/ai-reports/regenerate", headers=bearer_headers(user_id)
    )


async def versions(bearer_headers, client, code: str) -> list[tuple[int, str]]:
    res = await client.get(f"/api/v1/reports/{code}/ai-reports", headers=bearer_headers(MANAGER_ID))
    return [(i["version"], i["source"]) for i in res.json()["items"]]


async def test_regenerate_after_failure(bearer_headers, client, db, generator, seeded):
    generator.error = "VLM 응답 시간 초과 (180초)"
    code = await submit(bearer_headers, client)
    failed = (
        await client.get(f"/api/v1/reports/{code}", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert (failed["ai_status"], failed["ai_error"]) == ("failed", "VLM 응답 시간 초과 (180초)")
    generator.error = None

    res = await regenerate(bearer_headers, client, code)

    assert res.status_code == 202
    assert res.json() == {"ai_status": "pending"}
    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.SUCCEEDED
    detail = (
        await client.get(f"/api/v1/reports/{code}", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert (detail["ai_status"], detail["ai_error"]) == ("succeeded", None)  # 실패 이유는 비워진다
    assert await versions(bearer_headers, client, code) == [(1, "ai")]


async def test_regenerate_adds_new_version(bearer_headers, client, generator, seeded):
    code = await submit(bearer_headers, client)
    v1 = (
        await client.get(f"/api/v1/reports/{code}/ai-reports/1", headers=bearer_headers(MANAGER_ID))
    ).json()

    res = await regenerate(bearer_headers, client, code)

    assert res.status_code == 202
    assert await versions(bearer_headers, client, code) == [(1, "ai"), (2, "ai")]
    v2 = (
        await client.get(f"/api/v1/reports/{code}/ai-reports/2", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert v2["model"] == generator.model_name
    assert v2["based_on_version"] is None
    # 기존 버전은 그대로
    again = (
        await client.get(f"/api/v1/reports/{code}/ai-reports/1", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert again == v1 | {"photo": again["photo"]}  # 사진 주소 서명만 다를 수 있음

    timeline = (
        await client.get(f"/api/v1/reports/{code}/timeline", headers=bearer_headers(MANAGER_ID))
    ).json()
    titles = [(e["type"], e["title"]) for e in timeline["items"]]
    assert titles[-2:] == [
        ("AI_REPORT_GENERATED", "AI 보고서 초안 생성"),
        ("AI_REPORT_GENERATED", "AI 보고서 다시 생성"),
    ]
    assert timeline["items"][-1]["ref"]["version"] == 2


async def test_regenerate_fails_again(bearer_headers, client, db, generator, seeded):
    code = await submit(bearer_headers, client)
    generator.error = "VLM 응답 시간 초과 (180초)"

    res = await regenerate(bearer_headers, client, code)

    assert res.status_code == 202
    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "VLM 응답 시간 초과 (180초)"
    assert await versions(bearer_headers, client, code) == [(1, "ai")]  # 이전 보고서는 남아 있다


async def test_regenerate_invalid_state(bearer_headers, client, db, seeded):
    r3 = await db.scalar(select(Report).where(Report.code == "R-003"))
    r3.ai_status = AiStatus.PENDING
    await db.flush()

    done = await regenerate(bearer_headers, client, "R-004")
    pending = await regenerate(bearer_headers, client, "R-003")

    assert done.status_code == 409
    assert "완료된 제보" in done.json()["error"]["message"]
    assert pending.status_code == 409
    assert pending.json()["error"]["message"] == "AI 보고서를 이미 생성하는 중입니다."


async def test_regenerate_permissions(bearer_headers, client, db, seeded):
    other_manager = await other_site_manager(db)

    worker = await regenerate(bearer_headers, client, "R-002", WORKER_ID)
    other = await regenerate(bearer_headers, client, "R-002", other_manager)
    missing = await regenerate(bearer_headers, client, "R-999")
    anonymous = await client.post("/api/v1/reports/R-002/ai-reports/regenerate")

    assert worker.status_code == 403
    assert other.status_code == 403
    assert missing.status_code == 404
    assert anonymous.status_code == 401
    r2 = await db.scalar(select(Report).where(Report.code == "R-002"))
    assert r2.ai_status == AiStatus.SUCCEEDED  # 바뀌지 않음


async def test_regenerate_includes_additional_info(bearer_headers, client, db, generator, storage):
    """R-001 은 추가 정보 요청에 작업자가 사진 1장과 설명으로 답했다. 다시 생성하면 함께 보낸다."""
    await seed(db, storage)

    res = await regenerate(bearer_headers, client, "R-001")

    assert res.status_code == 202
    data = generator.calls[-1]
    assert data.description == "배관 연결부 아래에 액체가 고여요."
    assert len(data.images) == 2  # 원본 1장 + 추가 사진 1장
    assert data.images[0] == await storage.read("seed/report-1.jpg")
    assert data.images[1] == await storage.read("seed/report-1-additional.jpg")
    assert [(a.request, a.response, a.photo_count) for a in data.additional] == [
        (
            "배관 전체와 펌프 번호가 보이도록 촬영한 사진을 추가해주세요.",
            "배관과 설비 번호가 함께 보이는 사진을 추가했어요.",
            1,
        )
    ]


async def test_regenerate_counts_only_photos_sent(
    bearer_headers, client, db, generator, storage, monkeypatch
):
    """사진 수 제한으로 추가 사진이 빠지면 photo_count 는 실제로 보낸 수, 빠진 수는 따로 적는다."""
    await seed(db, storage)
    monkeypatch.setattr(ai_service, "MAX_IMAGES", 1)

    await regenerate(bearer_headers, client, "R-001")

    data = generator.calls[-1]
    assert len(data.images) == 1  # 원본 1장만
    assert data.original_photo_count == 1
    assert [(a.photo_count, a.photo_omitted) for a in data.additional] == [(0, 1)]


async def test_first_generation_has_no_additional_info(bearer_headers, client, generator, seeded):
    await submit(bearer_headers, client)

    assert generator.calls[-1].additional == []
    assert len(generator.calls[-1].images) == 1

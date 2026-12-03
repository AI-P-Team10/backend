"""AI 보고서 조회 API (생성은 test_ai_generation.py)."""

import pytest

from app.db.seed import SEED_PASSWORD_HASH, seed
from app.users.models import Site, User, UserRole
from tests.test_report_create import body, upload

WORKER = {"X-User-Id": "1"}  # 김현장 (R-001, R-002, R-004 제보자)
MANAGER = {"X-User-Id": "2"}  # 김관리
OTHER_WORKER = {"X-User-Id": "3"}  # 이작업 (R-003 제보자)


@pytest.fixture
async def seeded(db):
    await seed(db)


async def other_site_manager(db) -> dict[str, str]:
    site = Site(name="B 사업장")
    db.add(site)
    await db.flush()
    manager = User(
        site_id=site.id, email="manager@b-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="박관리", role=UserRole.MANAGER,
    )  # fmt: skip
    db.add(manager)
    await db.flush()
    return {"X-User-Id": str(manager.id)}


async def submit(client) -> str:
    """작업자 제보 제출 → 제보 코드. AI 생성은 FakeGenerator 가 바로 끝낸다."""
    file_id = await upload(client)
    res = await client.post("/api/v1/reports", headers=WORKER, json=body([file_id]))
    return res.json()["id"]


# ── GET /reports/{id}/ai-reports ───────────────────────────


async def test_list_versions(client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports", headers=MANAGER)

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


async def test_list_versions_empty_when_generation_failed(client, generator, seeded):
    generator.error = "VLM 응답 시간 초과 (180초)"
    code = await submit(client)

    res = await client.get(f"/api/v1/reports/{code}/ai-reports", headers=MANAGER)

    assert res.status_code == 200
    assert res.json() == {"items": []}


async def test_list_versions_after_generation(client, seeded):
    code = await submit(client)

    res = await client.get(f"/api/v1/reports/{code}/ai-reports", headers=MANAGER)
    items = res.json()["items"]

    assert [(i["version"], i["source"]) for i in items] == [(1, "ai")]


async def test_list_versions_permissions(client, db, seeded):
    other_manager = await other_site_manager(db)
    url = "/api/v1/reports/R-001/ai-reports"

    worker = await client.get(url, headers=WORKER)  # 본인 제보여도 작업자는 불가
    other = await client.get(url, headers=other_manager)
    missing = await client.get("/api/v1/reports/R-999/ai-reports", headers=MANAGER)
    anonymous = await client.get(url)

    assert worker.status_code == 403
    assert other.status_code == 403
    assert other.json()["error"]["message"] == "다른 사업장의 제보입니다."
    assert missing.status_code == 404
    assert anonymous.status_code == 401


# ── GET /reports/{id}/ai-reports/{version} ─────────────────


async def test_get_ai_generated_version(client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports/1", headers=MANAGER)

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


async def test_get_manager_edited_version(client, seeded):
    res = await client.get("/api/v1/reports/R-001/ai-reports/2", headers=MANAGER)

    body = res.json()
    assert body["source"] == "manager_edit"
    assert body["based_on_version"] == 1
    assert body["model"] is None
    assert body["created_by"] == {"id": 2, "name": "김관리"}
    assert body["content"]["title"] == "배관 연결부 주변 액체 누출 의심"


async def test_worker_can_view_own_report_version(client, seeded):
    """모바일 AI 보고서 모달, 타임라인 ref 로 작업자도 본인 제보의 보고서를 연다."""
    res = await client.get("/api/v1/reports/R-002/ai-reports/1", headers=WORKER)

    assert res.status_code == 200
    # 중 × 상 = 상
    assert res.json()["content"]["risk"]["level"] == "high"


async def test_get_generated_version_after_submit(client, generator, seeded):
    code = await submit(client)

    res = await client.get(f"/api/v1/reports/{code}/ai-reports/1", headers=WORKER)

    assert res.status_code == 200
    assert res.json()["model"] == generator.model_name
    assert res.json()["photo"] is not None


async def test_get_version_not_found(client, seeded):
    missing_version = await client.get("/api/v1/reports/R-002/ai-reports/2", headers=MANAGER)
    missing_report = await client.get("/api/v1/reports/R-999/ai-reports/1", headers=MANAGER)
    bad_version = await client.get("/api/v1/reports/R-002/ai-reports/abc", headers=MANAGER)

    assert missing_version.status_code == 404
    assert missing_version.json()["error"]["message"] == "AI 보고서를 찾을 수 없습니다 (v2)."
    assert missing_report.status_code == 404
    assert bad_version.status_code == 400


async def test_get_version_permissions(client, db, seeded):
    other_manager = await other_site_manager(db)
    url = "/api/v1/reports/R-001/ai-reports/1"

    other_worker = await client.get(url, headers=OTHER_WORKER)  # 남의 제보
    other = await client.get(url, headers=other_manager)
    anonymous = await client.get(url)

    assert other_worker.status_code == 403
    assert other_worker.json()["error"]["message"] == "본인이 등록한 제보만 볼 수 있습니다."
    assert other.status_code == 403
    assert anonymous.status_code == 401

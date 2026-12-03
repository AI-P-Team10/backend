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

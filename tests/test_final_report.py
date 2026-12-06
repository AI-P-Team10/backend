import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.actions.models import Action
from app.db.seed import seed
from app.files.storage import LocalStorage
from app.info_requests.models import InfoResponse
from app.reports.models import Report
from app.timeline.models import TimelineEvent
from tests.conftest import FakeGenerator
from tests.images import JPEG
from tests.test_actions import (
    MANAGER_ID,
    BearerHeaders,
    action_body,
    add_manager,
    upload_action_photo,
)


@pytest.fixture
async def seeded(db: AsyncSession, storage: LocalStorage) -> None:
    await seed(db, storage)


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("user_id", "code", "status", "error"),
    [
        (None, "R-004", 401, "UNAUTHORIZED"),
        (1, "R-004", 403, "FORBIDDEN"),
        (2, "R-999", 404, "NOT_FOUND"),
        (2, "R-001", 409, "INVALID_STATE"),
    ],
)
async def test_final_report_errors(
    client: AsyncClient,
    bearer_headers: BearerHeaders,
    user_id: int | None,
    code: str,
    status: int,
    error: str,
) -> None:
    response = await client.get(
        f"/api/v1/reports/{code}/final-report", headers=bearer_headers(user_id)
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == error


@pytest.mark.usefixtures("seeded")
async def test_final_report_rejects_cross_site_manager(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    foreign = await add_manager(db)
    response = await client.get(
        "/api/v1/reports/R-004/final-report", headers=bearer_headers(foreign.id)
    )
    assert response.status_code == 403


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize("has_draft", [False, True])
async def test_final_report_requires_completed_action(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders, has_draft: bool
) -> None:
    action = await db.scalar(select(Action).where(Action.report_id == 4))
    if has_draft:
        action.is_draft = True
    else:
        await db.delete(action)
    await db.flush()

    response = await client.get(
        "/api/v1/reports/R-004/final-report", headers=bearer_headers(MANAGER_ID)
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.usefixtures("seeded")
async def test_final_report_seeded_completion_timestamp(
    client: AsyncClient, bearer_headers: BearerHeaders
) -> None:
    response = await client.get(
        "/api/v1/reports/R-004/final-report", headers=bearer_headers(MANAGER_ID)
    )
    assert response.status_code == 200
    data = response.json()
    assert data["completed_at"] == "2026-11-28T10:00:00+09:00"
    assert data["ai_report"]["source"] == "ai"
    assert data["ai_report"]["version"] == 1
    assert data["assignee"] == data["action"]["recorded_by"] == {"id": 2, "name": "김관리"}


@pytest.mark.usefixtures("seeded")
async def test_final_report_combines_existing_details_and_signed_photos(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    headers = bearer_headers(MANAGER_ID)
    assignee = await add_manager(db, site_id=1)
    photo = await upload_action_photo(client, headers)
    request = await client.post(
        "/api/v1/reports/R-001/info-requests", headers=headers, json={"message": "교체 전 확인"}
    )
    assert request.status_code == 201
    answer = await client.post(
        f"/api/v1/info-requests/{request.json()['id']}/responses",
        headers=bearer_headers(1),
        json={"description": "두 번째 추가 제출"},
    )
    assert answer.status_code == 201
    result = await client.put(
        "/api/v1/reports/R-001/action",
        headers=headers,
        json=action_body(is_draft=False, assignee_id=assignee.id, file_ids=[photo]),
    )
    assert result.status_code == 200

    report = await db.get(Report, 1)
    action = await db.get(Action, result.json()["id"])
    await db.refresh(report)
    event_count = await db.scalar(select(func.count()).select_from(TimelineEvent))
    timestamps = (report.updated_at, report.completed_at, action.updated_at)
    response = await client.get("/api/v1/reports/R-001/final-report", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "R-001"
    assert data["assignee"] == {"id": assignee.id, "name": assignee.name}
    assert data["action"]["recorded_by"] == {"id": 2, "name": "김관리"}
    assert data["action"]["finding"] == action.finding
    assert data["action"]["action_taken"] == action.action_taken
    assert data["completed_at"].endswith("+09:00")
    assert (
        data["submission"]
        == (await client.get("/api/v1/reports/R-001/submission", headers=headers)).json()
    )
    assert (
        data["ai_report"]
        == (await client.get("/api/v1/reports/R-001/ai-reports/2", headers=headers)).json()
    )
    assert data["ai_report"]["source"] == "manager_edit"
    info_ids = list(
        await db.scalars(
            select(InfoResponse.id).where(InfoResponse.report_id == 1).order_by(InfoResponse.id)
        )
    )
    assert len(info_ids) == 2
    assert data["info_responses"] == [
        (await client.get(f"/api/v1/info-responses/{info_id}", headers=headers)).json()
        for info_id in info_ids
    ]
    assert data["submission"]["photos"]
    assert data["info_responses"][0]["photos"]
    assert [item["id"] for item in data["action"]["photos"]] == [photo]
    for item in (
        data["submission"]["photos"]
        + data["info_responses"][0]["photos"]
        + data["action"]["photos"]
    ):
        image = await client.get(f"/api/v1{item['url']}")
        assert image.status_code == 200 and image.content
    await db.refresh(report)
    await db.refresh(action)
    assert (report.updated_at, report.completed_at, action.updated_at) == timestamps
    assert await db.scalar(select(func.count()).select_from(TimelineEvent)) == event_count


@pytest.mark.usefixtures("seeded")
async def test_final_report_without_ai(
    client: AsyncClient, generator: FakeGenerator, bearer_headers: BearerHeaders
) -> None:
    generator.error = "AI 생성 실패"
    worker = bearer_headers(1)
    upload = await client.post(
        "/api/v1/files", headers=worker, files={"file": ("report.jpg", JPEG, "image/jpeg")}
    )
    assert upload.status_code == 201
    report = await client.post(
        "/api/v1/reports",
        headers=worker,
        json={"file_ids": [upload.json()["id"]], "location": "A동", "description": "누수"},
    )
    assert report.status_code == 201
    code = report.json()["id"]
    manager = bearer_headers(MANAGER_ID)
    completed = await client.put(
        f"/api/v1/reports/{code}/action", headers=manager, json=action_body(is_draft=False)
    )
    assert completed.status_code == 200
    response = await client.get(f"/api/v1/reports/{code}/final-report", headers=manager)
    assert response.status_code == 200
    assert response.json()["ai_report"] is None
    assert response.json()["info_responses"] == []

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.actions import service
from app.actions.models import Action
from app.db.seed import SEED_PASSWORD_HASH, seed
from app.db.session import get_db
from app.files.models import File, FileKind
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.main import app
from app.reports.models import AiStatus, Report, ReportStatus
from app.timeline.models import EventType, TimelineEvent
from app.users.models import Site, User, UserRole
from tests.images import JPEG

BearerHeaders = Callable[[int | None], dict[str, str]]
MANAGER_ID = 2


async def upload_action_photo(client: AsyncClient, headers: dict[str, str]) -> int:
    result = await client.post(
        "/api/v1/files", headers=headers, files={"file": ("action.jpg", JPEG, "image/jpeg")}
    )
    assert result.status_code == 201
    return result.json()["id"]


def action_body(**overrides: object) -> dict[str, object]:
    return {
        "finding": "연결부 패킹 마모로 누수 확인",
        "action_taken": "패킹 교체 및 바닥 정리",
        "file_ids": [],
        "assignee_id": MANAGER_ID,
        "is_draft": True,
    } | overrides


@pytest.fixture
async def seeded(db: AsyncSession) -> None:
    await seed(db)


async def add_manager(db: AsyncSession, site_id: int | None = None) -> User:
    if site_id is None:
        site = Site(name="다른 사업장")
        db.add(site)
        await db.flush()
        site_id = site.id
    user = User(
        site_id=site_id,
        name="추가 관리자",
        email="action-manager@example.com",
        role=UserRole.MANAGER,
        password_hash=SEED_PASSWORD_HASH,
    )
    db.add(user)
    await db.flush()
    return user


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    ("user_id", "code", "status", "error"),
    [
        (None, "R-001", 401, "UNAUTHORIZED"),
        (1, "R-001", 403, "FORBIDDEN"),
        (2, "R-999", 404, "NOT_FOUND"),
        (2, "R-004", 409, "INVALID_STATE"),
    ],
)
async def test_action_errors(
    client: AsyncClient,
    bearer_headers: BearerHeaders,
    user_id: int | None,
    code: str,
    status: int,
    error: str,
) -> None:
    result = await client.put(
        f"/api/v1/reports/{code}/action", headers=bearer_headers(user_id), json=action_body()
    )
    assert result.status_code == status
    assert result.json()["error"]["code"] == error


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize(
    "overrides", [{"finding": " "}, {"action_taken": None}, {"assignee_id": None}]
)
async def test_action_completion_requires_fields(
    client: AsyncClient, bearer_headers: BearerHeaders, overrides: dict[str, object]
) -> None:
    result = await client.put(
        "/api/v1/reports/R-001/action",
        headers=bearer_headers(MANAGER_ID),
        json=action_body(is_draft=False, **overrides),
    )
    assert result.status_code == 400
    assert result.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.usefixtures("seeded")
async def test_action_scope_and_assignee(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    foreign = await add_manager(db)
    url = "/api/v1/reports/R-001/action"
    forbidden = await client.put(url, headers=bearer_headers(foreign.id), json=action_body())
    assert forbidden.status_code == 403
    for invalid_id in (1, foreign.id, 999):
        result = await client.put(
            url, headers=bearer_headers(MANAGER_ID), json=action_body(assignee_id=invalid_id)
        )
        assert result.status_code == 400
        assert result.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.usefixtures("seeded")
async def test_action_draft_retry_photo_replacement_and_completion(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    manager = await add_manager(db, site_id=1)
    url = "/api/v1/reports/R-002/action"
    headers = bearer_headers(MANAGER_ID)
    first, second, third = [await upload_action_photo(client, headers) for _ in range(3)]
    payload = action_body(finding=None, action_taken="", file_ids=[first, second, first])
    draft = await client.put(url, headers=headers, json=payload)
    assert draft.status_code == 200
    result = draft.json()
    assert result["report_id"] == "R-002"
    assert (result["is_draft"], result["status"]) == (True, "in_progress")
    action_id = result["id"]
    assert (await client.put(url, headers=headers, json=payload)).json() == result

    async def linked_files() -> list[tuple[int, int]]:
        rows = await db.execute(
            select(File.id, File.sort_order)
            .where(File.action_id == action_id)
            .order_by(File.sort_order)
        )
        return [tuple(row) for row in rows]

    assert await linked_files() == [(first, 0), (second, 1)]
    edited = await client.put(
        url, headers=headers, json=action_body(file_ids=[third, first], assignee_id=manager.id)
    )
    assert edited.status_code == 200 and edited.json()["id"] == action_id
    assert await linked_files() == [(third, 0), (first, 1)]
    assert (await db.get(File, second)).action_id is None
    assert (await db.get(File, second)).kind is None

    other_headers = bearer_headers(manager.id)
    retained = await client.put(
        url,
        headers=other_headers,
        json=action_body(
            file_ids=[third, first], finding="다른 담당자가 확인", assignee_id=manager.id
        ),
    )
    assert retained.status_code == 200
    cleared = await client.put(url, headers=other_headers, json=action_body(assignee_id=manager.id))
    assert cleared.status_code == 200 and await linked_files() == []
    request = await client.post(
        "/api/v1/reports/R-002/info-requests", headers=headers, json={"message": "추가 확인"}
    )
    assert request.status_code == 201

    report = await db.get(Report, 2)
    report.ai_status = AiStatus.FAILED
    completed = await client.put(
        url, headers=other_headers, json=action_body(is_draft=False, assignee_id=manager.id)
    )
    assert completed.status_code == 200
    assert completed.json()["id"] == action_id
    assert completed.json()["status"] == "done"
    assert completed.json()["is_draft"] is False
    action = await db.get(Action, action_id)
    assert (action.assignee_id, report.assignee_id) == (manager.id, manager.id)
    assert action.updated_by == manager.id and report.completed_at is not None
    assert (
        await db.scalar(select(func.count()).select_from(Action).where(Action.report_id == 2)) == 1
    )
    assert (await db.get(InfoRequest, request.json()["id"])).status == InfoRequestStatus.CLOSED
    assert report.awaiting_info is False
    timeline = await client.get("/api/v1/reports/R-002/timeline", headers=headers)
    relevant = [
        item
        for item in timeline.json()["items"]
        if item["type"] in {"ACTION_RECORDED", "COMPLETED"}
    ]
    assert [item["type"] for item in relevant] == ["ACTION_RECORDED"] * 5 + ["COMPLETED"]
    assert all(
        (item["ref"]["kind"], item["ref"]["id"]) == ("action", action_id) for item in relevant[:-1]
    )
    assert (await client.put(url, headers=headers, json=payload)).status_code == 409


@pytest.mark.usefixtures("seeded")
async def test_action_rejects_foreign_and_linked_files(
    client: AsyncClient, db: AsyncSession, bearer_headers: BearerHeaders
) -> None:
    headers = bearer_headers(MANAGER_ID)
    owned = await upload_action_photo(client, headers)
    foreign = await upload_action_photo(client, bearer_headers(1))
    original = await db.scalar(select(File.id).where(File.report_id == 1))
    additional = await db.scalar(select(File.id).where(File.info_response_id.is_not(None)))
    assert (
        await client.put(
            "/api/v1/reports/R-001/action", headers=headers, json=action_body(file_ids=[owned])
        )
    ).status_code == 200

    for file_id in (owned, foreign, original, additional, 99999):
        result = await client.put(
            "/api/v1/reports/R-002/action", headers=headers, json=action_body(file_ids=[file_id])
        )
        assert result.status_code == 400
        assert result.json()["error"]["code"] == "VALIDATION_ERROR"
    assert await db.scalar(select(Action).where(Action.report_id == 2)) is None
    assert (await db.get(Report, 2)).status == ReportStatus.REVIEWING
    assert (await db.get(File, owned)).kind == FileKind.ACTION


@pytest.mark.usefixtures("seeded")
async def test_action_rolls_back_on_late_failure(
    client: AsyncClient,
    db: AsyncSession,
    bearer_headers: BearerHeaders,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = bearer_headers(MANAGER_ID)
    file_id = await upload_action_photo(client, headers)
    connection = await db.connection()

    async def request_db() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(
            bind=connection, join_transaction_mode="create_savepoint"
        ) as session:
            yield session

    original_add_event = service.add_event

    async def fail_at_completion(session: AsyncSession, **kwargs: object) -> TimelineEvent:
        if kwargs["type"] == EventType.COMPLETED:
            raise RuntimeError("late failure")
        return await original_add_event(session, **kwargs)

    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_db, request_db)
        patch.setattr(service, "add_event", fail_at_completion)
        result = await client.put(
            "/api/v1/reports/R-002/action",
            headers=headers,
            json=action_body(is_draft=False, file_ids=[file_id]),
        )
    assert result.status_code == 500
    assert await db.scalar(select(Action).where(Action.report_id == 2)) is None
    assert (await db.get(File, file_id, populate_existing=True)).action_id is None
    report = await db.get(Report, 2, populate_existing=True)
    assert report.status == ReportStatus.REVIEWING and report.completed_at is None
    assert (
        await db.scalar(
            select(TimelineEvent).where(
                TimelineEvent.report_id == 2, TimelineEvent.type == EventType.ACTION_RECORDED
            )
        )
        is None
    )


async def test_concurrent_action_creation_uses_one_row_and_event(
    engine: AsyncEngine, bearer_headers: BearerHeaders, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory.begin() as db:
        manager = await add_manager(db)
        report = Report(
            code="R-9900",
            site_id=manager.site_id,
            reporter_id=manager.id,
            location_text="동시 저장 테스트",
            description="동시 조치 기록",
        )
        db.add(report)
        await db.flush()
        report_id = report.id

    async def request_db() -> AsyncIterator[AsyncSession]:
        async with factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, request_db)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = bearer_headers(manager.id)
            results = await asyncio.wait_for(
                asyncio.gather(
                    *(
                        client.put(
                            "/api/v1/reports/R-9900/action",
                            headers=headers,
                            json=action_body(assignee_id=manager.id),
                        )
                        for _ in range(2)
                    )
                ),
                timeout=10,
            )
        assert [response.status_code for response in results] == [200, 200]
        assert results[0].json() == results[1].json()
        async with factory() as db:
            assert (
                await db.scalar(
                    select(func.count()).select_from(Action).where(Action.report_id == report_id)
                )
                == 1
            )
            assert (
                await db.scalar(
                    select(func.count())
                    .select_from(TimelineEvent)
                    .where(
                        TimelineEvent.report_id == report_id,
                        TimelineEvent.type == EventType.ACTION_RECORDED,
                    )
                )
                == 1
            )
    finally:
        async with factory.begin() as db:
            await db.execute(delete(TimelineEvent).where(TimelineEvent.report_id == report_id))
            await db.execute(delete(Action).where(Action.report_id == report_id))
            await db.execute(delete(Report).where(Report.id == report_id))
            await db.execute(delete(User).where(User.id == manager.id))
            await db.execute(delete(Site).where(Site.id == manager.site_id))

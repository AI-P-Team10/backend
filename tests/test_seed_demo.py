from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.ai_reports.models import AiReport
from app.db.seed import KST, seed
from app.db.seed_demo import DEMOS, seed_demo
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.reports.models import AiStatus, Report, ReportStatus

NOW = datetime(2026, 12, 6, 9, 0, tzinfo=KST)
MANAGER_ID = 2
WORKER_ID = 1


@pytest.fixture
async def demo(db):
    await seed(db)
    await seed_demo(db, now=NOW)


async def test_seed_demo_adds_recent_reports(db, demo):
    reports = (await db.scalars(select(Report).where(Report.id > 4).order_by(Report.id))).all()

    assert len(reports) == len(DEMOS) == 16
    assert [r.code for r in reports] == [f"R-{i:03d}" for i in range(5, 21)]
    # 모두 최근 7일 안
    assert all(NOW - timedelta(days=7) < r.submitted_at <= NOW for r in reports)
    by_status = {s: sum(r.status == s for r in reports) for s in ReportStatus}
    assert by_status == {
        ReportStatus.UNREVIEWED: 5,
        ReportStatus.REVIEWING: 4,
        ReportStatus.IN_PROGRESS: 4,
        ReportStatus.DONE: 3,
    }
    assert {r.reporter_id for r in reports} == {1, 3}
    # AI 실패 1건은 보고서가 없고, 나머지는 v1 이 있다
    failed = [r for r in reports if r.ai_status == AiStatus.FAILED]
    assert len(failed) == 1 and failed[0].ai_error
    ai_count = await db.scalar(
        select(func.count()).select_from(AiReport).where(AiReport.report_id > 4)
    )
    assert ai_count == 15
    # 답변 대기 중인 요청 1건
    waiting = [r for r in reports if r.awaiting_info]
    assert len(waiting) == 1
    request = await db.scalar(select(InfoRequest).where(InfoRequest.report_id == waiting[0].id))
    assert request.status == InfoRequestStatus.OPEN


async def test_seed_demo_works_through_api(bearer_headers, client, demo):
    listing = (
        await client.get("/api/v1/reports?size=100", headers=bearer_headers(MANAGER_ID))
    ).json()
    assert len(listing["items"]) == 20
    assert listing["items"][0]["id"] == "R-005"  # 가장 최근 제보가 먼저

    done = (
        await client.get("/api/v1/reports?status=done", headers=bearer_headers(MANAGER_ID))
    ).json()["items"]
    assert len(done) == 4  # R-004 + 데모 3건

    # 작업자 1 은 본인 제보만
    mine = (await client.get("/api/v1/reports?size=100", headers=bearer_headers(WORKER_ID))).json()[
        "items"
    ]
    assert mine and all(item["reporter"]["id"] == 1 for item in mine)

    # 상세·타임라인·AI 보고서가 열린다
    for code in ("R-005", "R-010", "R-020"):
        assert (
            await client.get(f"/api/v1/reports/{code}", headers=bearer_headers(MANAGER_ID))
        ).status_code == 200
        timeline = await client.get(
            f"/api/v1/reports/{code}/timeline", headers=bearer_headers(MANAGER_ID)
        )
        assert timeline.status_code == 200
        assert timeline.json()["items"][0]["type"] == "SUBMITTED"
    report = await client.get(
        "/api/v1/reports/R-005/ai-reports/1", headers=bearer_headers(MANAGER_ID)
    )
    assert report.status_code == 200


async def test_seed_demo_open_request_can_be_answered(bearer_headers, client, demo, db):
    request = await db.scalar(select(InfoRequest).where(InfoRequest.status == "open"))
    report = await db.get(Report, request.report_id)

    res = await client.post(
        f"/api/v1/info-requests/{request.id}/responses",
        headers=bearer_headers(report.reporter_id),
        json={"description": "다시 찍었습니다."},
    )
    assert res.status_code == 201

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.ai_reports.models import AiReport, AiReportSource
from app.reports.models import AiStatus, Report, ReportStatus
from app.users.models import Site, User, UserRole


async def _make_report(db) -> Report:
    site = Site(name="A 사업장")
    db.add(site)
    await db.flush()
    worker = User(
        site_id=site.id,
        email="worker@a-site.kr",
        password_hash="x",
        name="김현장",
        role=UserRole.WORKER,
    )
    db.add(worker)
    await db.flush()
    report = Report(
        code="R-001",
        site_id=site.id,
        reporter_id=worker.id,
        location_text="A동 / 생산 1구역",
        description="배관 연결부 아래에 액체가 고여요.",
    )
    db.add(report)
    await db.flush()
    await db.refresh(report)
    return report


async def test_report_defaults(db):
    report = await _make_report(db)

    assert report.status == ReportStatus.UNREVIEWED
    assert report.ai_status == AiStatus.PENDING
    assert report.awaiting_info is False
    assert report.is_draft is False
    assert report.created_at is not None


async def test_enum_stored_as_value(db):
    report = await _make_report(db)

    raw = await db.scalar(text("SELECT status FROM reports WHERE id = :id"), {"id": report.id})
    assert raw == "unreviewed"


async def test_invalid_enum_value_rejected(db):
    report = await _make_report(db)

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            await db.execute(
                text("UPDATE reports SET status = 'wrong' WHERE id = :id"), {"id": report.id}
            )


async def test_ai_report_version_unique(db):
    report = await _make_report(db)
    db.add(AiReport(report_id=report.id, version=1, source=AiReportSource.AI, content={}))
    await db.flush()

    with pytest.raises(IntegrityError):
        async with db.begin_nested():
            db.add(AiReport(report_id=report.id, version=1, source=AiReportSource.AI, content={}))
            await db.flush()

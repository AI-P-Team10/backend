import pytest
from sqlalchemy import select

from app.core.errors import AppError, ErrorCode
from app.reports.models import Report, ReportStatus
from app.reports.status import change_status
from app.timeline.models import EventType, TimelineEvent
from app.timeline.service import add_event
from app.users.models import Site, User, UserRole


@pytest.fixture
async def report(db) -> Report:
    site = Site(name="A 사업장")
    db.add(site)
    await db.flush()
    user = User(email="w@test.kr", password_hash="x", name="김현장", role=UserRole.WORKER)
    db.add(user)
    await db.flush()
    r = Report(
        code="R-T01",
        site_id=site.id,
        reporter_id=user.id,
        location_text="A동",
        description="테스트",
    )
    db.add(r)
    await db.flush()
    await db.refresh(r)
    return r


async def test_forward_transition_sets_timestamps(report):
    assert change_status(report, ReportStatus.REVIEWING) is True
    assert report.status == ReportStatus.REVIEWING
    assert report.acknowledged_at is not None
    assert report.completed_at is None

    assert change_status(report, ReportStatus.DONE) is True
    assert report.completed_at is not None


async def test_skip_forward_is_allowed(report):
    assert change_status(report, ReportStatus.IN_PROGRESS) is True
    assert report.acknowledged_at is not None


async def test_same_status_is_noop(report):
    assert change_status(report, ReportStatus.UNREVIEWED) is False


async def test_backward_transition_rejected(report):
    change_status(report, ReportStatus.IN_PROGRESS)
    with pytest.raises(AppError) as e:
        change_status(report, ReportStatus.REVIEWING)
    assert e.value.code == ErrorCode.INVALID_STATE
    assert e.value.status_code == 409


async def test_done_is_final(report):
    change_status(report, ReportStatus.DONE)
    with pytest.raises(AppError):
        change_status(report, ReportStatus.IN_PROGRESS)


async def test_add_event_default_title(db, report):
    await add_event(db, report_id=report.id, type=EventType.SUBMITTED)
    await add_event(
        db,
        report_id=report.id,
        type=EventType.INFO_REQUESTED,
        title="추가 사진 요청",
        ref_kind="info_request",
        ref_id=1,
    )

    events = (
        await db.scalars(select(TimelineEvent).where(TimelineEvent.report_id == report.id))
    ).all()
    assert [e.title for e in events] == ["작업자 제보 보고서 제출", "추가 사진 요청"]
    assert events[1].ref_kind == "info_request"


async def test_add_event_clips_long_text(db, report):
    event = await add_event(
        db,
        report_id=report.id,
        type=EventType.INFO_REQUESTED,
        title="제" * 300,
        detail="가" * 1000,
    )

    assert len(event.title) == 200
    assert len(event.detail) == 500
    assert event.detail.endswith("…")
    assert event.detail[:499] == "가" * 499


async def test_add_event_keeps_text_at_limit(db, report):
    event = await add_event(
        db, report_id=report.id, type=EventType.INFO_REQUESTED, detail="가" * 500
    )
    assert event.detail == "가" * 500

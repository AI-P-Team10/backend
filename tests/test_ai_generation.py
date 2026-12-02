"""AI 보고서 생성 흐름 (가짜 생성기 사용 — 실제 VLM 은 부르지 않는다)."""

import io
from contextlib import asynccontextmanager

import pytest
from PIL import Image
from sqlalchemy import select

from app.ai_reports.generator import GenerationError, prepare_image
from app.ai_reports.models import AiReport, AiReportSource
from app.ai_reports.service import generate_ai_report
from app.db.seed import seed
from app.files.models import File
from app.reports.models import AiStatus, Report
from app.timeline.models import EventType, TimelineEvent

WORKER = {"X-User-Id": "1"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 100


@pytest.fixture
async def seeded(db):
    await seed(db)


async def submit(client) -> str:
    photo = (
        await client.post(
            "/api/v1/files", headers=WORKER, files={"file": ("p.jpg", JPEG, "image/jpeg")}
        )
    ).json()["id"]
    res = await client.post(
        "/api/v1/reports",
        headers=WORKER,
        json={
            "file_ids": [photo],
            "location": "A동 / 생산 1구역",
            "equipment": "펌프 P-02",
            "description": "배관 연결부 아래에 액체가 고여요.",
        },
    )
    assert res.status_code == 201
    assert res.json()["ai_status"] == "pending"  # 응답 시점에는 아직 생성 전
    return res.json()["id"]


async def events(db, report: Report) -> list[EventType]:
    rows = await db.scalars(
        select(TimelineEvent).where(TimelineEvent.report_id == report.id).order_by(TimelineEvent.id)
    )
    return [e.type for e in rows]


async def test_ai_report_generated_after_submit(client, db, generator, seeded):
    code = await submit(client)

    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.SUCCEEDED
    assert report.title == "배관 연결부 하부 액체 누출 의심"  # AI 보고서 제목으로 갱신

    ai = await db.scalar(select(AiReport).where(AiReport.report_id == report.id))
    assert ai.version == 1
    assert ai.source == AiReportSource.AI
    assert ai.model == "fake-vlm"
    assert ai.content["risk"]["level"] == "medium"  # 서버 계산값까지 저장

    # 생성기에 제보 정보와 사진이 그대로 전달된다
    sent = generator.calls[0]
    assert sent.location == "A동 / 생산 1구역"
    assert sent.equipment == "펌프 P-02"
    assert sent.images == [JPEG]

    assert await events(db, report) == [EventType.SUBMITTED, EventType.AI_REPORT_GENERATED]

    detail = (await client.get(f"/api/v1/reports/{code}", headers=WORKER)).json()
    assert detail["ai_status"] == "succeeded"
    assert detail["latest_ai_report"]["version"] == 1
    assert detail["times"]["ai_generated_at"] is not None


async def test_ai_report_failure_recorded(client, db, generator, seeded):
    generator.error = "VLM 응답 시간 초과 (180초)"

    code = await submit(client)

    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "VLM 응답 시간 초과 (180초)"
    assert report.title == "배관 연결부 아래에 액체가 고여요."  # 임시 제목 유지
    assert await db.scalar(select(AiReport).where(AiReport.report_id == report.id)) is None
    assert await events(db, report) == [EventType.SUBMITTED, EventType.AI_REPORT_FAILED]


async def test_missing_photo_file_fails_generation(client, db, storage, seeded):
    code = await submit(client)
    # 이미 생성된 제보를 pending 으로 되돌리고 사진 파일을 지운 뒤 다시 생성

    report = await db.scalar(select(Report).where(Report.code == code))
    report.ai_status = AiStatus.PENDING
    photo = await db.scalar(select(File).where(File.report_id == report.id))
    await storage.delete(photo.path)
    await db.flush()

    calls = []

    class Spy:
        model_name = "spy"

        async def generate(self, data):
            calls.append(data)

    @asynccontextmanager
    async def session():
        yield db

    await generate_ai_report(report.id, session_factory=session, generator=Spy(), storage=storage)

    assert calls == []  # 사진이 없으면 VLM 을 부르지 않는다
    assert report.ai_status == AiStatus.FAILED
    assert "사진 파일이 없습니다" in report.ai_error


def make_photo(width: int, height: int, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (width, height), "white")
    out = io.BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    img.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_prepare_image_resizes_and_applies_exif_rotation():
    # 6 = 90도 회전 (세로로 찍은 휴대폰 사진)
    data = prepare_image(make_photo(3000, 2000, orientation=6), max_side=1024)

    with Image.open(io.BytesIO(data)) as img:
        assert img.format == "JPEG"
        assert img.size == (683, 1024)


def test_prepare_image_rejects_broken_file():
    with pytest.raises(GenerationError):
        prepare_image(b"not an image", max_side=1024)

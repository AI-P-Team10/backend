from sqlalchemy import func, select

from app.ai_reports.models import AiReport
from app.db.seed import seed
from app.files.models import File
from app.reports.models import Report, ReportStatus
from app.timeline.models import TimelineEvent
from app.users.models import User


async def test_seed_runs_and_is_idempotent(db):
    await seed(db)
    await seed(db)  # 두 번 돌려도 TRUNCATE 후 다시 넣으므로 같은 결과

    assert await db.scalar(select(func.count()).select_from(User)) == 3
    codes = (await db.scalars(select(Report.code).order_by(Report.code))).all()
    assert codes == ["R-001", "R-002", "R-003", "R-004"]

    # 임시 인증 ID 고정: 1=김현장, 2=김관리
    assert (await db.get(User, 1)).name == "김현장"
    assert (await db.get(User, 2)).name == "김관리"

    r4 = await db.scalar(select(Report).where(Report.code == "R-004"))
    assert r4.status == ReportStatus.DONE
    assert (
        await db.scalar(select(func.count()).select_from(AiReport).where(AiReport.report_id == 1))
        == 2
    )
    assert await db.scalar(select(func.count()).select_from(TimelineEvent)) == 16


async def test_seed_copies_photos_to_storage(client, db, storage):
    """storage 를 넘기면 시드 사진이 저장소에 복사돼, 상세의 사진 주소로 바로 받을 수 있다."""
    await seed(db, storage)

    paths = (await db.scalars(select(File.path).order_by(File.id))).all()
    assert len(paths) == 5  # 제보 4장 + R-001 추가 제출 1장
    for path in paths:
        assert await storage.read(path)

    detail = await client.get("/api/v1/reports/R-001", headers={"X-User-Id": "2"})
    photo = await client.get(f"/api/v1{detail.json()['photo']['url']}")  # 인증 헤더 없이
    assert photo.status_code == 200
    assert photo.headers["content-type"] == "image/jpeg"


async def test_seed_report_can_be_regenerated(client, db, storage):
    """시드 제보도 사진이 있어서 다시 생성할 수 있다 (생성은 FakeGenerator)."""
    await seed(db, storage)

    res = await client.post(
        "/api/v1/reports/R-002/ai-reports/regenerate", headers={"X-User-Id": "2"}
    )

    assert res.status_code == 202
    detail = (await client.get("/api/v1/reports/R-002", headers={"X-User-Id": "2"})).json()
    assert (detail["ai_status"], detail["ai_error"]) == ("succeeded", None)
    assert detail["latest_ai_report"]["version"] == 2

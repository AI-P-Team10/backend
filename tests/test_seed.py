from sqlalchemy import func, select

from app.ai_reports.models import AiReport
from app.db.seed import seed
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

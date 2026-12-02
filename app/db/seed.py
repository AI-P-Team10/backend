"""개발용 시드 데이터 (Figma 예시 기준).

실행: make seed  (또는 uv run python -m app.db.seed)
기존 데이터를 모두 지우고(TRUNCATE) 다시 넣는다. 운영 DB 에서 절대 실행하지 말 것.

임시 인증용 사용자 ID: 1 = 김현장(worker), 2 = 김관리(manager), 3 = 이작업(worker)
시드는 과거 시각을 그대로 넣어야 해서 change_status()/add_event() 대신 값을 직접 넣는다.
"""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.actions.models import Action
from app.ai_reports.models import AiReport, AiReportSource
from app.db.models import Base
from app.db.session import SessionLocal, engine
from app.files.models import File, FileKind
from app.info_requests.models import InfoRequest, InfoRequestStatus, InfoResponse
from app.master.models import Equipment, Location
from app.reports.models import AiStatus, Report, ReportStatus
from app.timeline.models import EventType, TimelineEvent
from app.timeline.service import DEFAULT_TITLES
from app.users.models import Site, User, UserRole

KST = timezone(timedelta(hours=9))
# 로그인 구현 전 임시 값. 로그인 담당이 해시 방식을 정하면 시드도 같이 바꾼다.
SEED_PASSWORD_HASH = "!seed-password-not-set"
AI_MODEL = "qwen3-vl:8b"


def kst(month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=KST)


async def truncate_all(db: AsyncSession) -> None:
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    await db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


def event(
    report: Report,
    type: EventType,
    at: datetime,
    actor: User | None = None,
    detail: str | None = None,
    title: str | None = None,
    ref_kind: str | None = None,
    ref_id: int | None = None,
) -> TimelineEvent:
    return TimelineEvent(
        report_id=report.id,
        type=type,
        actor_id=actor.id if actor else None,
        title=title or DEFAULT_TITLES[type],
        detail=detail,
        ref_kind=ref_kind,
        ref_id=ref_id,
        created_at=at,
    )


def ai_content(title: str, summary: str, observation: str, check_items: str) -> dict:
    return {
        "title": title,
        "report_summary": summary,
        "observation": observation,
        "check_items": check_items,
    }


async def seed(db: AsyncSession) -> None:
    await truncate_all(db)

    # 사업장 · 사용자
    site = Site(name="A 사업장")
    db.add(site)
    await db.flush()

    worker = User(
        site_id=site.id, email="worker@a-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="김현장", role=UserRole.WORKER, team="생산팀", phone="010-0000-0000",
    )  # fmt: skip
    manager = User(
        site_id=site.id, email="manager@a-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="김관리", role=UserRole.MANAGER, team="안전관리팀", phone="010-1111-1111",
    )  # fmt: skip
    worker2 = User(
        site_id=site.id, email="worker2@a-site.kr", password_hash=SEED_PASSWORD_HASH,
        name="이작업", role=UserRole.WORKER, team="생산팀",
    )  # fmt: skip
    db.add_all([worker, manager, worker2])
    await db.flush()

    # 위치 · 설비
    loc_a1 = Location(site_id=site.id, name="A동 / 생산 1구역")
    loc_a2 = Location(site_id=site.id, name="A동 / 가공구역")
    loc_b = Location(site_id=site.id, name="B동 / 출하장")
    loc_c = Location(site_id=site.id, name="C동 / 자재실")
    db.add_all([loc_a1, loc_a2, loc_b, loc_c])
    await db.flush()
    pump = Equipment(location_id=loc_a1.id, name="펌프 P-02")
    cutter = Equipment(location_id=loc_a2.id, name="절단기")
    forklift = Equipment(location_id=loc_b.id, name="지게차 F-01")
    rack = Equipment(location_id=loc_c.id, name="자재 랙 R-3")
    db.add_all([pump, cutter, forklift, rack])
    await db.flush()

    # R-001: 검토 중 · AI v1 → 관리자 수정 v2 · 추가 정보 요청/답변 완료
    r1 = Report(
        code="R-001", site_id=site.id, reporter_id=worker.id, assignee_id=manager.id,
        location_id=loc_a1.id, equipment_id=pump.id,
        location_text=loc_a1.name, equipment_text=pump.name,
        description="배관 연결부 아래에 액체가 고여요.",
        title="배관 연결부 아래 액체 흔적",
        status=ReportStatus.REVIEWING, ai_status=AiStatus.SUCCEEDED,
        submitted_at=kst(11, 30, 10, 20), acknowledged_at=kst(11, 30, 10, 35),
        created_at=kst(11, 30, 10, 20),
    )  # fmt: skip
    # R-002: 검토 중 · AI v1
    r2 = Report(
        code="R-002", site_id=site.id, reporter_id=worker.id, assignee_id=manager.id,
        location_id=loc_a2.id, equipment_id=cutter.id,
        location_text="A동 / 절단기", equipment_text=cutter.name,
        description="절단기 보호 덮개가 한쪽으로 빠져 있어요.",
        title="설비 보호 덮개 이탈",
        status=ReportStatus.REVIEWING, ai_status=AiStatus.SUCCEEDED,
        submitted_at=kst(11, 30, 9, 40), acknowledged_at=kst(11, 30, 9, 55),
        created_at=kst(11, 30, 9, 40),
    )  # fmt: skip
    # R-003: 미확인 · AI 생성 완료 (관리자 검토 대기)
    r3 = Report(
        code="R-003", site_id=site.id, reporter_id=worker2.id,
        location_id=loc_b.id, equipment_id=forklift.id,
        location_text=loc_b.name, equipment_text=forklift.name,
        description="출하장 통로에 팔레트가 쌓여서 지게차가 지나가기 어려워요.",
        title="출하장 통로 적재물",
        status=ReportStatus.UNREVIEWED, ai_status=AiStatus.SUCCEEDED,
        submitted_at=kst(11, 29, 15, 10), created_at=kst(11, 29, 15, 10),
    )  # fmt: skip
    # R-004: 완료 · 조치 기록
    r4 = Report(
        code="R-004", site_id=site.id, reporter_id=worker.id, assignee_id=manager.id,
        location_id=loc_c.id, equipment_id=rack.id,
        location_text=loc_c.name, equipment_text=rack.name,
        description="자재 랙 위 박스가 기울어져 떨어질 것 같아요.",
        title="자재 랙 상단 적재물 기울어짐",
        status=ReportStatus.DONE, ai_status=AiStatus.SUCCEEDED,
        submitted_at=kst(11, 27, 14, 0), acknowledged_at=kst(11, 27, 14, 30),
        completed_at=kst(11, 28, 10, 0), created_at=kst(11, 27, 14, 0),
    )  # fmt: skip
    db.add_all([r1, r2, r3, r4])
    await db.flush()

    # 사진 (실제 파일은 없음, 경로만)
    for i, r in enumerate([r1, r2, r3, r4], start=1):
        db.add(
            File(
                uploader_id=r.reporter_id, kind=FileKind.ORIGINAL, report_id=r.id,
                path=f"seed/report-{i}.jpg", mime="image/jpeg", size=1_830_211,
                created_at=r.submitted_at,
            )
        )  # fmt: skip

    # AI 보고서
    db.add_all([
        AiReport(
            report_id=r1.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "배관 연결부 아래 액체 흔적 제보",
                "배관 연결부 아래 액체 흔적 · A동 / 펌프 P-02",
                "연결부 아래에 액체로 보이는 흔적이 관찰됨",
                "설비 누출 여부와 연결부 주변을 확인합니다.",
            ),
            created_at=kst(11, 30, 10, 21),
        ),
        AiReport(
            report_id=r1.id, version=2, source=AiReportSource.MANAGER_EDIT,
            based_on_version=1, created_by=manager.id,
            content=ai_content(
                "배관 연결부 주변 액체 흔적 제보",
                "배관 연결부 주변 액체 흔적 · A동 / 펌프 P-02",
                "연결부 아래와 주변 바닥에 액체로 보이는 흔적이 관찰됨",
                "설비 누출 여부와 전체 배관 상태 확인 필요",
            ),
            created_at=kst(11, 30, 10, 50),
        ),
        AiReport(
            report_id=r2.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "설비 보호 덮개 이탈 제보",
                "설비 보호 덮개 이탈 · A동 / 절단기",
                "절단기 보호 덮개가 고정 위치에서 벗어나 있음",
                "덮개 고정 상태와 작동 중 노출 위험을 확인합니다.",
            ),
            created_at=kst(11, 30, 9, 41),
        ),
        AiReport(
            report_id=r3.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "출하장 통로 적재물 제보",
                "출하장 통로 적재물 · B동 / 지게차 F-01",
                "지게차 통로에 팔레트가 적재되어 통행 폭이 좁아짐",
                "통로 확보 여부와 지게차 동선을 확인합니다.",
            ),
            created_at=kst(11, 29, 15, 11),
        ),
        AiReport(
            report_id=r4.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "자재 랙 상단 적재물 기울어짐 제보",
                "자재 랙 상단 적재물 기울어짐 · C동 / 자재 랙 R-3",
                "랙 상단 박스가 한쪽으로 기울어 낙하 가능성이 있음",
                "적재 상태와 랙 고정 상태를 확인합니다.",
            ),
            created_at=kst(11, 27, 14, 1),
        ),
    ])  # fmt: skip

    # R-001 추가 정보 요청 · 답변
    rq1 = InfoRequest(
        report_id=r1.id, requested_by=manager.id, target_user_id=worker.id,
        message="배관 전체와 펌프 번호가 보이도록 촬영한 사진을 추가해주세요.",
        status=InfoRequestStatus.ANSWERED,
        created_at=kst(11, 30, 10, 40), answered_at=kst(11, 30, 10, 55),
    )  # fmt: skip
    db.add(rq1)
    await db.flush()
    ir1 = InfoResponse(
        request_id=rq1.id, report_id=r1.id, responder_id=worker.id,
        description="배관과 설비 번호가 함께 보이는 사진을 추가했어요.",
        created_at=kst(11, 30, 10, 55),
    )  # fmt: skip
    db.add(ir1)
    await db.flush()
    db.add(
        File(
            uploader_id=worker.id, kind=FileKind.ADDITIONAL, info_response_id=ir1.id,
            path="seed/report-1-additional.jpg", mime="image/jpeg", size=1_524_002,
            created_at=kst(11, 30, 10, 55),
        )
    )  # fmt: skip

    # R-004 조치 기록
    act4 = Action(
        report_id=r4.id, finding="랙 상단 박스 2개가 기울어져 있었음",
        action_taken="박스를 하단으로 옮기고 랙 고정 상태 점검 완료",
        assignee_id=manager.id, is_draft=False, updated_by=manager.id,
        updated_at=kst(11, 28, 10, 0),
    )  # fmt: skip
    db.add(act4)
    await db.flush()

    # 타임라인
    loc_detail = "{} · 원본 사진 첨부"
    db.add_all([
        event(r1, EventType.SUBMITTED, kst(11, 30, 10, 20), worker,
              loc_detail.format("A동 / 펌프 P-02"), ref_kind="submission"),
        event(r1, EventType.AI_REPORT_GENERATED, kst(11, 30, 10, 21),
              ref_kind="ai_report", ref_id=1),
        event(r1, EventType.ACKNOWLEDGED, kst(11, 30, 10, 35), manager),
        event(r1, EventType.INFO_REQUESTED, kst(11, 30, 10, 40), manager,
              title="추가 사진 요청", ref_kind="info_request", ref_id=rq1.id),
        event(r1, EventType.REPORT_REVISED, kst(11, 30, 10, 50), manager,
              ref_kind="ai_report", ref_id=2),
        event(r1, EventType.INFO_SUBMITTED, kst(11, 30, 10, 55), worker,
              ref_kind="info_response", ref_id=ir1.id),

        event(r2, EventType.SUBMITTED, kst(11, 30, 9, 40), worker,
              loc_detail.format("A동 / 절단기"), ref_kind="submission"),
        event(r2, EventType.AI_REPORT_GENERATED, kst(11, 30, 9, 41),
              ref_kind="ai_report", ref_id=1),
        event(r2, EventType.ACKNOWLEDGED, kst(11, 30, 9, 55), manager),

        event(r3, EventType.SUBMITTED, kst(11, 29, 15, 10), worker2,
              loc_detail.format("B동 / 지게차 F-01"), ref_kind="submission"),
        event(r3, EventType.AI_REPORT_GENERATED, kst(11, 29, 15, 11),
              ref_kind="ai_report", ref_id=1),

        event(r4, EventType.SUBMITTED, kst(11, 27, 14, 0), worker,
              loc_detail.format("C동 / 자재 랙 R-3"), ref_kind="submission"),
        event(r4, EventType.AI_REPORT_GENERATED, kst(11, 27, 14, 1),
              ref_kind="ai_report", ref_id=1),
        event(r4, EventType.ACKNOWLEDGED, kst(11, 27, 14, 30), manager),
        event(r4, EventType.ACTION_RECORDED, kst(11, 28, 9, 30), manager,
              ref_kind="action", ref_id=act4.id),
        event(r4, EventType.COMPLETED, kst(11, 28, 10, 0), manager),
    ])  # fmt: skip

    await db.commit()


async def main() -> None:
    async with SessionLocal() as db:
        await seed(db)
    await engine.dispose()
    print("시드 완료: 사용자 3명(1=김현장, 2=김관리, 3=이작업), 제보 R-001~R-004")


if __name__ == "__main__":
    asyncio.run(main())

# ruff: noqa: E501 — 예시 데이터 문장은 줄바꿈하지 않는다
"""개발용 시드 데이터 (Figma 예시 기준).

실행: make seed  (또는 uv run python -m app.db.seed)
기존 데이터를 모두 지우고(TRUNCATE) 다시 넣는다. 운영 DB 에서 절대 실행하지 말 것.
seed() 는 테스트가 쓰는 고정 데이터(R-001~R-004)이고, 실행하면 seed_demo() 로
프론트 연동용 최근 7일 제보 16건(R-005~R-020)을 더 넣는다.

개발용 사용자 ID: 1 = 김현장(worker), 2 = 김관리(manager), 3 = 이작업(worker)
시드는 과거 시각을 그대로 넣어야 해서 change_status()/add_event() 대신 값을 직접 넣는다.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.actions.models import Action
from app.ai_reports.models import AiReport, AiReportSource
from app.ai_reports.schemas import (
    AccidentType,
    AiReportContent,
    Certainty,
    EvidenceSource,
    Hazard,
    HazardCategory,
    Level,
    Observation,
    RiskAssessment,
)
from app.core.config import settings
from app.db.models import Base
from app.db.session import SessionLocal, engine
from app.files.models import File, FileKind
from app.files.storage import Storage, get_storage
from app.info_requests.models import InfoRequest, InfoRequestStatus, InfoResponse
from app.master.models import Equipment, Location
from app.reports.models import AiStatus, Report, ReportStatus
from app.timeline.models import EventType, TimelineEvent
from app.timeline.service import DEFAULT_TITLES
from app.users.models import Site, User, UserRole

KST = timezone(timedelta(hours=9))
# README에 공개된 개발 계정 비밀번호의 Argon2id 해시.
SEED_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$CF2Dx6BktoFgZBtM7khXyw"
    "$BOfSt2xpKshzzar6MC8qVsMcTqoQPXgi9IunyJS0w+Y"
)
AI_MODEL = "qwen3-vl:8b-instruct"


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


def ai_content(
    title: str,
    summary: str,
    accident_type: AccidentType,
    observations: list[tuple[str, EvidenceSource, Certainty]],
    hazards: list[tuple[HazardCategory, str]],
    risk: tuple[Level, Level, str],
    immediate_actions: list[str],
    check_items: list[str],
    limitations: str | None = None,
    photo_summary: str | None = None,
) -> dict:
    """AiReportContent 양식으로 만들고 검증까지 거친 dict (DB JSON 저장용)."""
    content = AiReportContent(
        photo_summary=photo_summary or observations[0][0],
        photo_matches=True,
        title=title,
        report_summary=summary,
        accident_type=accident_type,
        observations=[Observation(text=t, source=s, certainty=c) for t, s, c in observations],
        hazards=[Hazard(category=c, text=t) for c, t in hazards],
        risk=RiskAssessment(likelihood=risk[0], severity=risk[1], reason=risk[2]),
        immediate_actions=immediate_actions,
        check_items=check_items,
        limitations=limitations,
    )
    return content.model_dump(mode="json")


SEED_PHOTO_DIR = Path(__file__).parent / "seed_photos"  # 출처는 seed_photos/README.md


async def save_photo(storage: Storage | None, key: str) -> int:
    """시드 사진을 저장소 key 에 복사하고 크기를 돌려준다.
    storage 가 없으면(대부분의 테스트) 복사하지 않고 크기만 쓴다."""
    data = (SEED_PHOTO_DIR / Path(key).name).read_bytes()
    if storage is not None:
        await storage.save(key, data)
    return len(data)


async def seed(db: AsyncSession, storage: Storage | None = None) -> None:
    """전체 데이터를 지우고 다시 넣는다. storage 를 넘기면 시드 사진 파일도 저장소에 복사한다."""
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

    # 사진: app/db/seed_photos/ 의 파일을 저장소 seed/ 에 복사한다 (storage 가 없으면 경로만)
    for i, r in enumerate([r1, r2, r3, r4], start=1):
        key = f"seed/report-{i}.jpg"
        db.add(
            File(
                uploader_id=r.reporter_id, kind=FileKind.ORIGINAL, report_id=r.id,
                path=key, mime="image/jpeg", size=await save_photo(storage, key),
                created_at=r.submitted_at,
            )
        )  # fmt: skip

    # AI 보고서
    P, D = EvidenceSource.PHOTO, EvidenceSource.DESCRIPTION
    OK, GUESS = Certainty.CONFIRMED, Certainty.INFERRED
    H, M = Level.HIGH, Level.MEDIUM
    db.add_all([
        AiReport(
            report_id=r1.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "배관 연결부 하부 액체 누출 의심",
                "배관 연결부 아래 액체 흔적 · A동 / 펌프 P-02",
                AccidentType.CHEMICAL,
                [
                    ("배관 연결부 아래 바닥에 액체로 보이는 흔적이 있음", P, OK),
                    ("연결부 플랜지 주변에서 누출된 것으로 보임", P, GUESS),
                    ("작업자는 연결부 아래에 액체가 고인다고 설명함", D, OK),
                ],
                [
                    (HazardCategory.MACHINE, "연결부 체결 불량 또는 개스킷 손상으로 누출이 계속될 수 있음"),
                    (HazardCategory.MEDIA, "바닥의 액체로 인해 통행 중 미끄러질 수 있음"),
                ],
                (M, M, "누출 물질이 확인되지 않아 유해성 판단이 어려움(정보 부족)"),
                ["주변 접근 통제", "물질 확인 전 맨손 접촉 금지"],
                ["누출 물질 종류와 MSDS 확인", "연결부 체결 상태와 개스킷 점검", "누출량과 지속 여부 확인"],
                "사진만으로는 액체의 종류와 정확한 누출 지점을 특정할 수 없음",
            ),
            created_at=kst(11, 30, 10, 21),
        ),
        AiReport(
            report_id=r1.id, version=2, source=AiReportSource.MANAGER_EDIT,
            based_on_version=1, created_by=manager.id,
            content=ai_content(
                "배관 연결부 주변 액체 누출 의심",
                "배관 연결부 주변 액체 흔적 · A동 / 펌프 P-02",
                AccidentType.CHEMICAL,
                [
                    ("연결부 아래와 주변 바닥에 액체로 보이는 흔적이 있음", P, OK),
                    ("연결부 플랜지 주변에서 누출된 것으로 보임", P, GUESS),
                    ("작업자는 연결부 아래에 액체가 고인다고 설명함", D, OK),
                ],
                [
                    (HazardCategory.MACHINE, "연결부 체결 불량 또는 개스킷 손상으로 누출이 계속될 수 있음"),
                    (HazardCategory.MEDIA, "바닥의 액체로 인해 통행 중 미끄러질 수 있음"),
                ],
                (M, M, "누출 물질이 확인되지 않아 유해성 판단이 어려움(정보 부족)"),
                ["주변 접근 통제", "물질 확인 전 맨손 접촉 금지"],
                ["누출 물질 종류와 MSDS 확인", "설비 누출 여부와 전체 배관 상태 확인"],
                "사진만으로는 액체의 종류와 정확한 누출 지점을 특정할 수 없음",
            ),
            created_at=kst(11, 30, 10, 50),
        ),
        AiReport(
            report_id=r2.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "절단기 보호 덮개 이탈 제보",
                "설비 보호 덮개 이탈 · A동 / 절단기",
                AccidentType.CUT,
                [
                    ("절단기 보호 덮개가 고정 위치에서 벗어나 있음", P, OK),
                    ("덮개 고정부가 풀려 있는 것으로 보임", P, GUESS),
                ],
                [
                    (HazardCategory.MACHINE, "방호장치가 제 위치에 없어 작동 중 날에 신체가 닿을 수 있음"),
                    (HazardCategory.MANAGEMENT, "작업 전 방호장치 점검이 이루어지지 않았을 수 있음"),
                ],
                (M, H, "덮개가 없는 상태로 작동하면 절단 사고로 이어질 수 있음"),
                ["덮개 복구 전 절단기 사용 중지"],
                ["덮개 고정 상태와 고정부 손상 여부 확인", "작동 중 날 노출 범위 확인"],
            ),
            created_at=kst(11, 30, 9, 41),
        ),
        AiReport(
            report_id=r3.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "출하장 지게차 통로 적재물 제보",
                "출하장 통로 적재물 · B동 / 지게차 F-01",
                AccidentType.COLLISION,
                [
                    ("지게차 통로에 팔레트가 적재되어 있음", P, OK),
                    ("적재물로 인해 통행 폭이 좁아져 있음", P, OK),
                ],
                [
                    (HazardCategory.MEDIA, "통로 폭이 좁아 지게차와 보행자가 부딪힐 수 있음"),
                    (HazardCategory.MANAGEMENT, "통로 적재 금지 구역 관리가 되지 않고 있을 수 있음"),
                ],
                (M, H, "지게차 운행 중 보행자와 충돌하면 중상으로 이어질 수 있음"),
                ["적재물 이동 전 지게차 서행 및 유도자 배치"],
                ["통로 확보 여부 확인", "지게차 동선과 보행 동선 분리 여부 확인"],
            ),
            created_at=kst(11, 29, 15, 11),
        ),
        AiReport(
            report_id=r4.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
            content=ai_content(
                "자재 랙 상단 적재물 기울어짐 제보",
                "자재 랙 상단 적재물 기울어짐 · C동 / 자재 랙 R-3",
                AccidentType.STRUCK_BY,
                [
                    ("랙 상단 박스가 한쪽으로 기울어져 있음", P, OK),
                    ("박스가 랙 가장자리 밖으로 일부 나와 있는 것으로 보임", P, GUESS),
                ],
                [
                    (HazardCategory.MEDIA, "기울어진 적재물이 아래로 떨어져 작업자가 맞을 수 있음"),
                    (HazardCategory.MANAGEMENT, "상단 적재 기준이 지켜지지 않았을 수 있음"),
                ],
                (M, M, "상단 적재물이 떨어지면 아래 작업자가 다칠 수 있음"),
                ["랙 하부 통행 제한"],
                ["적재 상태와 랙 고정 상태 확인", "상단 적재 중량 기준 준수 여부 확인"],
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
            path="seed/report-1-additional.jpg", mime="image/jpeg",
            size=await save_photo(storage, "seed/report-1-additional.jpg"),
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
    if settings.ENV != "local":
        raise SystemExit("개발용 시드는 ENV=local에서만 실행할 수 있습니다.")

    from app.db.seed_demo import DEMOS, seed_demo  # seed_demo 가 이 모듈을 import 한다

    async with SessionLocal() as db:
        await seed(db, get_storage())
        await seed_demo(db)
    await engine.dispose()
    last = 4 + len(DEMOS)
    print(f"시드 완료: 사용자 3명(1=김현장, 2=김관리, 3=이작업), 제보 R-001~R-{last:03d}")


if __name__ == "__main__":
    asyncio.run(main())

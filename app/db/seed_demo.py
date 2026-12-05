# ruff: noqa: E501 — 예시 데이터 문장은 줄바꿈하지 않는다
"""프론트 연동용 데모 데이터. seed() 다음에 실행한다 (python -m app.db.seed 가 둘 다 넣음).

seed() 의 R-001~R-004 는 테스트가 기대하는 고정 데이터라 그대로 두고, 여기서는
실행 시각 기준 최근 7일에 제보 16건(R-005~R-020)을 더 넣는다.
목록·검색·상태/기간 필터, 대시보드 7일 현황, 작업자 홈 요약을 확인할 수 있게
상태(미확인·검토 중·처리 중·완료)와 제보자(1=김현장, 3=이작업)를 섞었다.

특수한 경우
- AI 생성 실패(failed) 1건: ai_error 있음, AI 보고서 없음
- 답변 대기 중인 추가 정보 요청 1건: awaiting_info=true (김현장에게 온 요청)
- 처리 중은 조치 기록 임시 저장(is_draft=true), 완료는 조치 기록 + 완료 이벤트

pending(생성 중)은 넣지 않는다. 서버를 다시 켜면 pending 제보를 실제로 생성하기 때문이다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.actions.models import Action
from app.ai_reports.models import AiReport, AiReportSource
from app.ai_reports.schemas import AccidentType, Certainty, EvidenceSource, HazardCategory, Level
from app.db.seed import AI_MODEL, KST, ai_content, event, save_photo
from app.files.models import File, FileKind
from app.info_requests.models import InfoRequest, InfoRequestStatus
from app.master.models import Equipment, Location
from app.reports.models import AiStatus, Report, ReportStatus
from app.reports.service import report_code
from app.timeline.models import EventType
from app.users.models import User

P, D = EvidenceSource.PHOTO, EvidenceSource.DESCRIPTION
OK, GUESS = Certainty.CONFIRMED, Certainty.INFERRED
H, M, L = Level.HIGH, Level.MEDIUM, Level.LOW
MACHINE, MEDIA, MAN, MANAGEMENT = (
    HazardCategory.MACHINE,
    HazardCategory.MEDIA,
    HazardCategory.MAN,
    HazardCategory.MANAGEMENT,
)

U, R, IP, DONE = (
    ReportStatus.UNREVIEWED,
    ReportStatus.REVIEWING,
    ReportStatus.IN_PROGRESS,
    ReportStatus.DONE,
)
AI_FAILED_ERROR = "AI 서버 응답 시간이 초과되었습니다. 다시 생성해 주세요."


@dataclass
class Demo:
    location: str  # seed() 의 위치 이름
    description: str
    title: str
    status: ReportStatus
    hours_ago: int  # 제출 시각 = 실행 시각 - hours_ago
    photo: str  # seed_photos 의 파일 (seed() 가 저장소에 복사해 둔 것)
    accident: AccidentType
    observations: list[tuple[str, EvidenceSource, Certainty]]
    hazards: list[tuple[HazardCategory, str]]
    risk: tuple[Level, Level, str]
    actions: list[str]
    checks: list[str]
    by_worker2: bool = False  # 제보자: 기본 1=김현장, True 면 3=이작업
    ai_failed: bool = False
    open_request: str | None = None  # 답변 대기 중인 추가 정보 요청 메시지
    finding: str | None = None  # 처리 중·완료: 현장 확인 내용
    action_taken: str | None = None


A1, A2, B, C = "A동 / 생산 1구역", "A동 / 가공구역", "B동 / 출하장", "C동 / 자재실"
PIPE, CUTTER, FORKLIFT, RACK = (
    "seed/report-1.jpg",
    "seed/report-2.jpg",
    "seed/report-3.jpg",
    "seed/report-4.jpg",
)

DEMOS: list[Demo] = [
    # 미확인 5건 (오늘~어제)
    Demo(
        A2,
        "절단기 비상정지 버튼을 눌러도 날이 바로 안 멈춰요.",
        "절단기 비상정지 지연",
        U,
        1,
        CUTTER,
        AccidentType.CUT,
        [
            ("절단기 날 주변에 방호 덮개가 설치되어 있음", P, OK),
            ("비상정지 후에도 날이 계속 돈다고 설명함", D, OK),
        ],
        [
            (MACHINE, "비상정지 장치가 제때 작동하지 않으면 날에 신체가 닿을 수 있음"),
            (MANAGEMENT, "비상정지 장치 정기 점검 여부가 확인되지 않음"),
        ],
        (M, H, "비상정지가 늦으면 절단 사고로 이어질 수 있음"),
        ["비상정지 점검 전 절단기 사용 중지"],
        ["비상정지 버튼 작동 시간 측정", "브레이크 장치 마모 확인"],
    ),
    Demo(
        B,
        "지게차 후진할 때 경보음이 안 들려요.",
        "지게차 후진 경보음 불량",
        U,
        3,
        FORKLIFT,
        AccidentType.COLLISION,
        [
            ("출하장 통로에 지게차 작업 공간이 있음", P, OK),
            ("후진 경보음이 들리지 않는다고 설명함", D, OK),
        ],
        [
            (MACHINE, "후진 경보가 없어 주변 보행자가 지게차 접근을 알기 어려움"),
            (MEDIA, "적재물로 시야가 가려질 수 있음"),
        ],
        (H, H, "보행자와 충돌하면 중상으로 이어질 수 있음"),
        ["수리 전 유도자 배치 후 운행"],
        ["후진 경보 장치 작동 확인", "경광등 작동 확인"],
    ),
    Demo(
        C,
        "자재실 안쪽 조명이 나가서 어두워요.",
        "자재실 조명 고장",
        U,
        6,
        RACK,
        AccidentType.SLIP_TRIP,
        [("자재 랙 사이 통로가 보임", P, OK), ("안쪽 조명이 꺼져 있다고 설명함", D, OK)],
        [(MEDIA, "어두운 통로에서 바닥 물건에 걸려 넘어질 수 있음")],
        (M, L, "어두운 곳에서 넘어짐 위험이 있으나 통행량이 적음"),
        ["휴대용 조명 사용"],
        ["조명 교체", "통로 바닥 적치물 확인"],
        by_worker2=True,
    ),
    Demo(
        A1,
        "펌프 P-02 쪽에서 타는 냄새가 나요.",
        "펌프 주변 탄 냄새",
        U,
        20,
        PIPE,
        AccidentType.FIRE_EXPLOSION,
        [("펌프와 배관이 보임", P, OK), ("펌프 쪽에서 타는 냄새가 난다고 설명함", D, OK)],
        [(MACHINE, "모터 과열이나 전선 손상으로 화재가 날 수 있음")],
        (M, H, "냄새의 원인이 확인되지 않았음(정보 부족)"),
        ["펌프 주변 가연물 치우기"],
        ["모터 온도 확인", "전원 케이블 손상 여부 확인"],
        ai_failed=True,
    ),
    Demo(
        B,
        "출하장 바닥 보행선이 지워져서 안 보여요.",
        "출하장 보행선 지워짐",
        U,
        26,
        FORKLIFT,
        AccidentType.COLLISION,
        [
            ("출하장 바닥에 팔레트와 지게차 통로가 있음", P, OK),
            ("보행선이 지워졌다고 설명함", D, OK),
        ],
        [
            (MEDIA, "보행 통로가 구분되지 않아 지게차와 부딪힐 수 있음"),
            (MANAGEMENT, "통로 표시 관리가 되지 않음"),
        ],
        (M, H, "지게차와 보행자 동선이 섞일 수 있음"),
        ["임시 안전 콘으로 보행 통로 표시"],
        ["보행선 재도색 일정 확인"],
        by_worker2=True,
    ),
    # 검토 중 4건
    Demo(
        A1,
        "배관 보온재가 찢어져서 안쪽 배관이 보여요.",
        "배관 보온재 손상",
        R,
        30,
        PIPE,
        AccidentType.TEMPERATURE,
        [
            ("배관 연결부 주변이 보임", P, OK),
            ("보온재가 찢어져 배관이 드러나 있다고 설명함", D, OK),
        ],
        [(MACHINE, "뜨거운 배관에 손이 닿으면 화상을 입을 수 있음")],
        (M, M, "배관 온도가 확인되지 않았음(정보 부족)"),
        ["손상 부위 접촉 금지 표시"],
        ["배관 표면 온도 확인", "보온재 교체"],
        open_request="찢어진 부분이 잘 보이게 가까이에서 한 장 더 찍어 주세요.",
    ),
    Demo(
        A2,
        "절단기 주변 바닥에 쇳가루가 많이 쌓여 있어요.",
        "절단기 주변 쇳가루 적치",
        R,
        44,
        CUTTER,
        AccidentType.SLIP_TRIP,
        [
            ("절단 작업 중 불꽃과 금속 조각이 튀고 있음", P, OK),
            ("바닥에 쇳가루가 쌓였다고 설명함", D, OK),
        ],
        [
            (MEDIA, "쇳가루에 미끄러지거나 눈에 들어갈 수 있음"),
            (MAN, "보안경 착용 여부가 확인되지 않음"),
        ],
        (M, M, "청소 주기만 지키면 줄일 수 있는 위험"),
        ["작업 후 바닥 청소"],
        ["보안경 착용 확인", "청소 주기 확인"],
    ),
    Demo(
        C,
        "랙 맨 아래 지지대가 휘어 있어요.",
        "자재 랙 하단 지지대 휨",
        R,
        52,
        RACK,
        AccidentType.COLLAPSE,
        [("랙에 박스가 여러 단 적재되어 있음", P, OK), ("하단 지지대가 휘었다고 설명함", D, OK)],
        [
            (MACHINE, "지지대가 버티지 못하면 랙이 무너질 수 있음"),
            (MANAGEMENT, "랙 허용 하중 표시가 확인되지 않음"),
        ],
        (M, H, "랙이 무너지면 주변 작업자가 크게 다칠 수 있음"),
        ["상단 적재물 일부 내리기", "랙 주변 통행 제한"],
        ["지지대 변형 정도 확인", "허용 하중 확인"],
        by_worker2=True,
    ),
    Demo(
        B,
        "팔레트가 4단까지 쌓여 있어서 흔들려요.",
        "팔레트 과다 적재",
        R,
        70,
        FORKLIFT,
        AccidentType.STRUCK_BY,
        [("출하장에 팔레트가 높게 쌓여 있음", P, OK), ("팔레트가 흔들린다고 설명함", D, OK)],
        [(MEDIA, "높이 쌓인 팔레트가 넘어져 작업자가 맞을 수 있음")],
        (M, M, "흔들림 정도가 확인되지 않았음(정보 부족)"),
        ["팔레트 주변 접근 제한"],
        ["적재 높이 기준 확인"],
    ),
    # 처리 중 4건 (조치 기록 임시 저장)
    Demo(
        A2,
        "절단기 덮개 고정 나사가 하나 빠져 있어요.",
        "절단기 덮개 고정 나사 빠짐",
        IP,
        75,
        CUTTER,
        AccidentType.CUT,
        [("절단기 날 덮개가 보임", P, OK), ("고정 나사가 빠졌다고 설명함", D, OK)],
        [(MACHINE, "덮개가 흔들려 날이 노출될 수 있음")],
        (M, H, "덮개가 빠지면 절단 사고로 이어질 수 있음"),
        ["나사 보강 전 사용 중지"],
        ["덮개 고정 상태 확인"],
        finding="덮개 오른쪽 고정 나사 1개 빠짐 확인",
        action_taken="예비 나사 주문, 도착 전까지 사용 중지",
    ),
    Demo(
        A1,
        "펌프 아래 받침대가 녹슬어 있어요.",
        "펌프 받침대 부식",
        IP,
        96,
        PIPE,
        AccidentType.OTHER,
        [("펌프와 배관 하부가 보임", P, OK), ("받침대가 녹슬었다고 설명함", D, OK)],
        [(MACHINE, "받침대가 약해지면 진동으로 배관 연결부가 손상될 수 있음")],
        (L, M, "당장 위험하지는 않으나 진행 여부를 봐야 함"),
        [],
        ["부식 범위 확인", "도장 일정 확인"],
        finding="받침대 하단 부식 확인, 두께 감소는 크지 않음",
        action_taken="녹 제거 후 방청 도장 예정",
    ),
    Demo(
        B,
        "출하장 입구 바닥이 패여서 지게차가 덜컹거려요.",
        "출하장 입구 바닥 파임",
        IP,
        110,
        FORKLIFT,
        AccidentType.COLLISION,
        [("출하장 바닥과 지게차 통로가 보임", P, OK), ("입구 바닥이 패였다고 설명함", D, OK)],
        [(MEDIA, "지게차가 흔들려 적재물이 떨어질 수 있음")],
        (M, M, "파인 깊이가 확인되지 않았음(정보 부족)"),
        ["파인 곳 표시"],
        ["파인 크기 측정", "보수 공사 일정 확인"],
        by_worker2=True,
        finding="입구 오른쪽 바닥 30cm 정도 파임",
        action_taken="임시로 철판 덮음, 보수 업체 연락 중",
    ),
    Demo(
        C,
        "랙 사이 통로에 빈 박스가 쌓여 있어요.",
        "자재실 통로 빈 박스 적치",
        IP,
        125,
        RACK,
        AccidentType.SLIP_TRIP,
        [("랙 사이 통로가 보임", P, OK), ("빈 박스가 쌓여 있다고 설명함", D, OK)],
        [(MEDIA, "통로가 좁아져 걸려 넘어질 수 있음"), (MANAGEMENT, "폐박스 처리 기준이 없음")],
        (M, L, "통로를 비우면 바로 해결되는 위험"),
        ["통로 박스 치우기"],
        ["폐박스 보관 장소 지정"],
        finding="통로 2곳에 빈 박스 적치",
        action_taken="1곳 정리 완료, 나머지 정리 중",
    ),
    # 완료 3건
    Demo(
        A1,
        "배관 밸브 손잡이가 빠져 있어요.",
        "배관 밸브 손잡이 빠짐",
        DONE,
        130,
        PIPE,
        AccidentType.OTHER,
        [("배관과 밸브가 보임", P, OK), ("밸브 손잡이가 빠졌다고 설명함", D, OK)],
        [(MACHINE, "비상시 밸브를 잠그지 못할 수 있음")],
        (L, M, "비상 차단이 늦어질 수 있음"),
        [],
        ["손잡이 재설치"],
        finding="밸브 손잡이 분리 확인",
        action_taken="손잡이 재설치하고 작동 확인 완료",
    ),
    Demo(
        A2,
        "절단기 옆 소화기가 없어졌어요.",
        "절단기 주변 소화기 없음",
        DONE,
        140,
        CUTTER,
        AccidentType.FIRE_EXPLOSION,
        [("절단 작업 중 불꽃이 튀고 있음", P, OK), ("소화기가 없어졌다고 설명함", D, OK)],
        [(MANAGEMENT, "불꽃 작업 구역에 소화기가 없어 초기 진화가 어려움")],
        (M, H, "불꽃 작업 중 화재가 나면 초기 대응이 어려움"),
        ["옆 구역 소화기 가져다 두기"],
        ["소화기 비치 위치 확인"],
        by_worker2=True,
        finding="소화기가 다른 구역으로 옮겨져 있었음",
        action_taken="소화기 원위치, 비치 위치 표시 부착",
    ),
    Demo(
        C,
        "자재실 문이 잘 안 닫혀요.",
        "자재실 출입문 닫힘 불량",
        DONE,
        150,
        RACK,
        AccidentType.CAUGHT_IN,
        [("자재실 내부가 보임", P, OK), ("문이 잘 안 닫힌다고 설명함", D, OK)],
        [(MACHINE, "문이 갑자기 닫히며 손이 낄 수 있음")],
        (L, L, "위험은 낮으나 불편 사항"),
        [],
        ["도어 클로저 점검"],
        finding="도어 클로저 유압 부족",
        action_taken="도어 클로저 교체 완료",
    ),
]


async def seed_demo(db: AsyncSession, now: datetime | None = None) -> None:
    """seed() 다음에 호출한다. 사진은 seed() 가 복사해 둔 파일을 다시 쓴다. commit 까지 한다."""
    now = (now or datetime.now(KST)).astimezone(KST).replace(second=0, microsecond=0)
    worker = await db.get(User, 1)
    manager = await db.get(User, 2)
    worker2 = await db.get(User, 3)
    locations = {loc.name: loc for loc in (await db.scalars(select(Location))).all()}
    equipment = {e.location_id: e for e in (await db.scalars(select(Equipment))).all()}
    sizes: dict[str, int] = {}

    for demo in DEMOS:
        reporter = worker2 if demo.by_worker2 else worker
        loc = locations[demo.location]
        equip = equipment[loc.id]
        at = now - timedelta(hours=demo.hours_ago)
        acked = at + timedelta(minutes=15) if demo.status != U else None
        recorded = at + timedelta(hours=3)
        done = at + timedelta(hours=5) if demo.status == DONE else None

        report = Report(
            site_id=loc.site_id, reporter_id=reporter.id,
            assignee_id=manager.id if demo.status != U else None,
            location_id=loc.id, equipment_id=equip.id,
            location_text=loc.name, equipment_text=equip.name,
            description=demo.description, title=demo.title,
            status=demo.status,
            ai_status=AiStatus.FAILED if demo.ai_failed else AiStatus.SUCCEEDED,
            ai_error=AI_FAILED_ERROR if demo.ai_failed else None,
            awaiting_info=demo.open_request is not None,
            submitted_at=at, acknowledged_at=acked, completed_at=done, created_at=at,
        )  # fmt: skip
        report.code = f"tmp-{demo.hours_ago}"  # id 가 정해지기 전 임시 값 (unique 제약 때문)
        db.add(report)
        await db.flush()
        report.code = report_code(report.id)
        await db.flush()

        if demo.photo not in sizes:
            sizes[demo.photo] = await save_photo(None, demo.photo)
        db.add(
            File(
                uploader_id=reporter.id, kind=FileKind.ORIGINAL, report_id=report.id,
                path=demo.photo, mime="image/jpeg", size=sizes[demo.photo], created_at=at,
            )
        )  # fmt: skip

        events = [
            event(report, EventType.SUBMITTED, at, reporter,
                  f"{loc.name} · 사진 1장 첨부", ref_kind="submission"),
        ]  # fmt: skip
        if demo.ai_failed:
            events.append(
                event(report, EventType.AI_REPORT_FAILED, at + timedelta(minutes=10),
                      detail=AI_FAILED_ERROR)
            )  # fmt: skip
        else:
            db.add(
                AiReport(
                    report_id=report.id, version=1, source=AiReportSource.AI, model=AI_MODEL,
                    content=ai_content(
                        demo.title, f"{demo.title} · {loc.name}", demo.accident,
                        demo.observations, demo.hazards, demo.risk, demo.actions, demo.checks,
                    ),
                    created_at=at + timedelta(minutes=1),
                )
            )  # fmt: skip
            events.append(
                event(report, EventType.AI_REPORT_GENERATED, at + timedelta(minutes=1),
                      ref_kind="ai_report", ref_id=1)
            )  # fmt: skip
        if acked:
            events.append(event(report, EventType.ACKNOWLEDGED, acked, manager))

        if demo.open_request:
            request = InfoRequest(
                report_id=report.id, requested_by=manager.id, target_user_id=reporter.id,
                message=demo.open_request, status=InfoRequestStatus.OPEN,
                created_at=at + timedelta(minutes=30),
            )  # fmt: skip
            db.add(request)
            await db.flush()
            events.append(
                event(report, EventType.INFO_REQUESTED, request.created_at, manager,
                      demo.open_request, ref_kind="info_request", ref_id=request.id)
            )  # fmt: skip

        if demo.status in (IP, DONE):
            action = Action(
                report_id=report.id, finding=demo.finding, action_taken=demo.action_taken,
                assignee_id=manager.id, is_draft=demo.status == IP, updated_by=manager.id,
                updated_at=done or recorded,
            )  # fmt: skip
            db.add(action)
            await db.flush()
            events.append(
                event(report, EventType.ACTION_RECORDED, recorded, manager,
                      ref_kind="action", ref_id=action.id)
            )  # fmt: skip
            if done:
                events.append(event(report, EventType.COMPLETED, done, manager))

        db.add_all(events)

    await db.commit()

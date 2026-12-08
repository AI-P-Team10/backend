"""AI 보고서 양식 — 「현장 유해·위험요인 보고서」 (`ai_reports.content` JSON의 형태).

근거
- 산업안전보건법 제36조, 고용노동부 고시 「사업장 위험성평가에 관한 지침」
  → 유해·위험요인 파악 → 위험성 결정 → 감소대책 → 기록 순서
- KOSHA GUIDE X-14-2014 「4M 리스크 평가 기법」 → 위험요인 4M 분류, 가능성 × 중대성
- 산업재해 발생 형태 분류 → 예상 사고 유형

보고서 구성 (화면 표시 순서)
  1. 보고 개요      위치·설비·제보 일시·제보자 — DB 값으로 채운다 (이 스키마에 없음, AI가 쓰지 않음)
  2. 사진 확인      photo_summary, photo_matches (false 면 "사진과 설명이 다를 수 있음" 경고)
     제보 요약      title, report_summary, accident_type          ← Figma "보고서 제목", "제보 내용"
  3. 관찰 내용      observations (근거·확실성 표시)                ← Figma "관찰 내용"
  4. 유해·위험요인  hazards (4M)
  5. 위험성 판단    risk (가능성·중대성은 AI 제안, 수준은 서버 계산, 관리자가 수정해 확정)
  6. 즉시 조치 권고 immediate_actions
  7. 현장 확인 사항 check_items                                    ← Figma "현장 확인 사항"
  8. 판단 한계      limitations
  (완료 보고서는 여기에 조치 기록(actions)을 더해 보여준다)

같은 스키마를 세 곳에서 쓴다
- VLM 2단계 호출 시 `format`으로 넘기는 JSON 스키마: `AiReportDraft.model_json_schema()`
  (risk.level 은 computed_field 라 입력 스키마에 없다 → AI가 정하지 않음)
- 저장 전 검증: `AiReportContent` (= 1단계 photo_summary + 2단계 초안)
- 관리자 수정(새 버전) 요청 본문 검증
"""

from enum import StrEnum

from pydantic import BaseModel, Field, computed_field

from app.ai_reports.models import AiReportSource
from app.core.schemas import KSTDatetime, Schema, UserRef
from app.reports.models import AiStatus
from app.reports.schemas import PhotoRef


class AccidentType(StrEnum):
    """예상 사고 유형 (산업재해 발생 형태 분류 기준)."""

    FALL_FROM_HEIGHT = "떨어짐"
    SLIP_TRIP = "넘어짐"
    COLLISION = "부딪힘"
    STRUCK_BY = "물체에 맞음"
    COLLAPSE = "무너짐"
    CAUGHT_IN = "끼임"
    CUT = "절단·베임·찔림"
    ELECTRIC_SHOCK = "감전"
    FIRE_EXPLOSION = "화재·폭발"
    CHEMICAL = "화학물질 누출·접촉"
    TEMPERATURE = "이상온도 접촉"
    OVEREXERTION = "불균형 및 무리한 동작"
    OTHER = "기타"


class EvidenceSource(StrEnum):
    PHOTO = "photo"  # 사진에서 보임
    DESCRIPTION = "description"  # 작업자 설명


class Certainty(StrEnum):
    CONFIRMED = "confirmed"  # 근거에서 직접 확인됨
    INFERRED = "inferred"  # 근거로 추정함 (단정 아님)


class HazardCategory(StrEnum):
    """4M (KOSHA GUIDE X-14-2014)."""

    MACHINE = "machine"  # 설비: 기계·장치 결함, 방호장치 미비
    MEDIA = "media"  # 작업환경: 통로, 바닥, 조명, 정리정돈, 유해물질
    MAN = "man"  # 사람: 불안전한 행동, 보호구 미착용
    MANAGEMENT = "management"  # 관리: 작업 절차, 표지, 점검·교육 미흡


class Level(StrEnum):
    HIGH = "high"  # 상 / 대
    MEDIUM = "medium"  # 중
    LOW = "low"  # 하 / 소


_SCORE = {Level.LOW: 1, Level.MEDIUM: 2, Level.HIGH: 3}


def risk_level(likelihood: Level, severity: Level) -> Level:
    """3×3 위험성 판단: 가능성 점수 × 중대성 점수 → 6 이상 high, 3~4 medium, 1~2 low.

    |            | 중대성 low | medium | high   |
    | 가능성 high | medium(3)  | high(6) | high(9) |
    | medium     | low(2)     | medium(4) | high(6) |
    | low        | low(1)     | low(2)  | medium(3) |
    """
    score = _SCORE[likelihood] * _SCORE[severity]
    if score >= 6:
        return Level.HIGH
    if score >= 3:
        return Level.MEDIUM
    return Level.LOW


class Observation(BaseModel):
    text: str = Field(description="관찰한 사실 한 가지. 개조식 명사형 종결 (~있음, ~보임)")
    source: EvidenceSource = Field(description="근거: photo(사진) 또는 description(작업자 설명)")
    certainty: Certainty = Field(description="confirmed(직접 확인) 또는 inferred(추정)")


class Hazard(BaseModel):
    category: HazardCategory = Field(description="4M 분류: machine, media, man, management")
    text: str = Field(description="유해·위험요인. 무엇이 어떤 사고로 이어질 수 있는지")


class RiskAssessment(BaseModel):
    likelihood: Level = Field(description="발생 가능성: high(상), medium(중), low(하)")
    severity: Level = Field(description="사고 시 중대성: high(대), medium(중), low(소)")
    reason: str = Field(description="가능성과 중대성을 그렇게 판단한 이유 한두 문장")

    @computed_field  # 응답·저장에는 포함되고, VLM 입력 스키마에는 없다
    @property
    def level(self) -> Level:
        return risk_level(self.likelihood, self.severity)


class PhotoDescription(BaseModel):
    """1단계(사진만) 응답."""

    photo_summary: str = Field(description="사진에 실제로 보이는 것만 묘사. 여러 장이면 장마다")


class AiReportDraft(BaseModel):
    """2단계(사진 묘사 + 제보 정보) 응답. 필드 순서 = VLM 이 작성하는 순서."""

    photo_matches: bool = Field(
        description="작업자가 설명한 상황이 사진 묘사에 나타나면 true, 아니면 false"
    )
    title: str = Field(max_length=40, description="보고서 제목. '~ 제보' 또는 '~ 의심' 형태")
    report_summary: str = Field(description="제보 내용 한 줄 요약. '현상 · 위치 / 설비' 형식")
    accident_type: AccidentType = Field(description="방치 시 가장 일어나기 쉬운 사고")
    observations: list[Observation] = Field(min_length=1, max_length=5)
    hazards: list[Hazard] = Field(min_length=1, max_length=4)
    risk: RiskAssessment
    immediate_actions: list[str] = Field(
        max_length=3, description="관리자 확인 전이라도 즉시 할 조치. 없으면 빈 배열"
    )
    check_items: list[str] = Field(
        min_length=1, max_length=5, description="관리자가 현장에서 확인할 사항"
    )
    limitations: str | None = Field(
        default=None, description="사진·설명만으로 판단할 수 없는 것. 없으면 null"
    )


UNCERTAIN_REASON = "정보 부족으로 한 단계 높게 판단함"
_STEP_UP = {Level.LOW: Level.MEDIUM, Level.MEDIUM: Level.HIGH, Level.HIGH: Level.HIGH}


def raise_risk_if_uncertain(draft: AiReportDraft) -> AiReportDraft:
    """근거가 부족하면 발생 가능성을 한 단계 높인다 (안전 쪽 판단). 이 규칙은 서버에서만 적용한다.
    프롬프트에 넣었더니 작은 모델이 규칙 문장을 limitations 에 그대로 옮겨 써서 뺐다 (#111).

    근거 부족 = 사진이 설명과 다르거나(photo_matches=false), 사진에서 확인한 관찰이 하나도 없음.
    모델이 이미 높였으면(reason 에 '정보 부족') 다시 높이지 않는다.
    """
    has_photo_evidence = any(o.source == EvidenceSource.PHOTO for o in draft.observations)
    if (draft.photo_matches and has_photo_evidence) or "정보 부족" in draft.risk.reason:
        return draft
    risk = draft.risk.model_copy(
        update={
            "likelihood": _STEP_UP[draft.risk.likelihood],
            "reason": f"{UNCERTAIN_REASON}. {draft.risk.reason}",
        }
    )
    return draft.model_copy(update={"risk": risk})


class AiReportContent(AiReportDraft):
    """저장되는 보고서 본문 = 1단계 사진 묘사 + 2단계 초안. 관리자 수정본도 이 형태로 검증한다."""

    photo_summary: str = Field(description="사진에 실제로 보이는 것 (1단계, 설명을 보기 전 작성)")


# ── API 응답 ────────────────────────────────────────────────


class AiReportVersionItem(Schema):
    """버전 하나의 정보 (A04 「수정 이력」 한 줄)."""

    version: int
    source: AiReportSource  # ai(AI 생성) / manager_edit(관리자 수정)
    based_on_version: int | None  # 관리자 수정본이 고친 원래 버전
    model: str | None  # AI 생성일 때 모델 이름
    created_by: UserRef | None  # 관리자 수정일 때 수정한 사람
    created_at: KSTDatetime


class AiReportVersionList(Schema):
    """GET /reports/{id}/ai-reports — 버전 목록, 오래된 순."""

    items: list[AiReportVersionItem]


class AiReportRevisionCreate(Schema):
    """POST /reports/{id}/ai-reports/{version}/revisions — 관리자 수정 저장.
    본문 전체를 보낸다 (GET 으로 받은 content 를 고쳐서 그대로). risk.level 은 보내도 무시하고
    서버가 가능성 × 중대성으로 다시 계산한다."""

    content: AiReportContent


class AiReportRegenerateResponse(Schema):
    """POST /reports/{id}/ai-reports/regenerate — 202. 결과는 제보 상세의 ai_status 로 확인한다."""

    ai_status: AiStatus  # 항상 pending


class AiReportDetailResponse(AiReportVersionItem):
    """GET /reports/{id}/ai-reports/{version} — 특정 버전 본문.
    「생성 당시 AI 보고서 · v1」 모달, 모바일 AI 보고서 모달, 타임라인 ref(kind=ai_report)."""

    report_id: str  # 제보 코드 (R-001)
    photo: PhotoRef | None  # 대표 사진 (원본 첫 장)
    content: AiReportContent  # 보고서 본문. risk.level 은 서버 계산값

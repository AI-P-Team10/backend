import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.ai_reports.generator import AdditionalInfo
from app.ai_reports.models import AiReport
from app.ai_reports.prompt import SYSTEM_PROMPT, build_photo_prompt, build_user_prompt
from app.ai_reports.schemas import AccidentType, AiReportContent, AiReportDraft, Level, risk_level
from app.db.seed import seed

H, M, L = Level.HIGH, Level.MEDIUM, Level.LOW


@pytest.mark.parametrize(
    ("likelihood", "severity", "expected"),
    [
        (H, H, H), (H, M, H), (M, H, H),
        (H, L, M), (L, H, M), (M, M, M),
        (M, L, L), (L, M, L), (L, L, L),
    ],
)  # fmt: skip
def test_risk_level_matrix(likelihood, severity, expected):
    assert risk_level(likelihood, severity) == expected


VALID = {
    "photo_summary": "배관 아래 바닥에 액체가 고여 있음",
    "photo_matches": True,
    "title": "배관 연결부 하부 액체 누출 의심",
    "report_summary": "배관 연결부 아래 액체 흔적 · A동 / 펌프 P-02",
    "accident_type": "화학물질 누출·접촉",
    "observations": [{"text": "바닥에 액체가 있음", "source": "photo", "certainty": "confirmed"}],
    "hazards": [{"category": "media", "text": "미끄러짐 위험"}],
    "risk": {"likelihood": "medium", "severity": "high", "reason": "정보 부족"},
    "immediate_actions": [],
    "check_items": ["누출 물질 확인"],
    "limitations": None,
}


def test_content_computes_risk_level():
    content = AiReportContent.model_validate(VALID)

    assert content.accident_type == AccidentType.CHEMICAL
    assert content.model_dump(mode="json")["risk"]["level"] == "high"


def test_vlm_schema_does_not_ask_for_risk_level():
    """위험성 수준은 서버가 계산한다. VLM에 넘기는 입력 스키마에는 level 이 없어야 한다."""
    schema = AiReportDraft.model_json_schema()
    risk = schema["$defs"]["RiskAssessment"]

    assert "level" not in risk["properties"]
    assert set(schema["required"]) >= {"title", "observations", "hazards", "risk", "check_items"}
    # 사진 묘사는 1단계에서 따로 받는다. 2단계는 사진·설명 일치 판단부터 쓴다
    assert "photo_summary" not in schema["properties"]
    assert list(schema["properties"])[0] == "photo_matches"


@pytest.mark.parametrize(
    "patch",
    [
        {"accident_type": "교통사고"},  # 분류에 없는 값
        {"observations": []},  # 관찰 내용 최소 1개
        {"check_items": []},  # 현장 확인 사항 최소 1개
        {"risk": {"likelihood": "매우높음", "severity": "high", "reason": "-"}},
        {"title": "가" * 41},  # 제목 40자 제한
    ],
)
def test_invalid_content_rejected(patch):
    with pytest.raises(ValidationError):
        AiReportContent.model_validate(VALID | patch)


def test_user_prompt_contains_report_info():
    prompt = build_user_prompt(
        photo_summary="바닥에 액체가 있음",
        location="A동 / 생산 1구역",
        equipment=None,
        description="액체가 고임",
    )

    assert "[사진 묘사]\n바닥에 액체가 있음" in prompt
    assert "A동 / 생산 1구역" in prompt
    assert "미입력" in prompt
    assert "액체가 고임" in prompt
    assert "confirmed" in SYSTEM_PROMPT and "inferred" in SYSTEM_PROMPT


def test_user_prompt_without_additional_has_no_section():
    prompt = build_user_prompt(
        photo_summary="바닥에 액체가 있음",
        location="A동",
        equipment=None,
        description="액체가 고임",
    )

    assert "[추가 제출]" not in prompt


def test_user_prompt_contains_additional_info():
    prompt = build_user_prompt(
        photo_summary="바닥에 액체가 있음",
        location="A동",
        equipment="펌프 P-02",
        description="액체가 고임",
        additional=[
            AdditionalInfo(
                request="배관 전체 사진을 추가해주세요.", response="추가했어요.", photo_count=1
            ),
            AdditionalInfo(request="냄새가 나나요?", response=None, photo_count=0),
        ],
    )

    assert (
        "[추가 제출]\n"
        "1. 관리자 요청: 배관 전체 사진을 추가해주세요.\n"
        "   작업자 답변: 추가했어요. (사진 1장 추가)\n"
        "2. 관리자 요청: 냄새가 나나요?\n"
        "   작업자 답변: 설명 없음\n"
    ) in prompt
    assert prompt.index("[제보 정보]") < prompt.index("[추가 제출]")
    assert "[추가 제출]" in SYSTEM_PROMPT


async def test_seed_ai_reports_match_format(db):
    await seed(db)

    reports = (await db.scalars(select(AiReport))).all()

    assert reports
    for report in reports:
        AiReportContent.model_validate(report.content)


def test_photo_prompt_counts_images():
    assert build_photo_prompt(1) == "사진을 묘사하라."
    assert build_photo_prompt(2) == "사진 2장을 모두 묘사하라."

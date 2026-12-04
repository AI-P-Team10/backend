# ruff: noqa: E501 — 프롬프트 문장은 줄바꿈하지 않는다 (LLM에 그대로 전달)
"""AI 보고서 생성 프롬프트 — 2단계 호출.

1단계 (사진만)   PHOTO_SYSTEM_PROMPT + 사진        → PhotoDescription {photo_summary}
                 작업자 설명을 보여주지 않는다. 설명 내용을 사진에서 본 것처럼 쓰는 것을 막기 위함
                 (한 번에 보내면 8B 모델이 설명 속 현상을 사진 묘사에 섞는 것을 테스트에서 확인함)
2단계 (글만)     SYSTEM_PROMPT + build_user_prompt(사진 묘사 + 제보 정보 + 추가 제출) → AiReportDraft
                 사진은 다시 보내지 않는다. 사진 근거는 1단계 묘사만 쓴다.

추가 제출(관리자 추가 정보 요청 → 작업자 답변)이 있으면 다시 생성할 때 함께 넣는다.
추가 사진은 1단계에 원본 사진 뒤에 붙여 보내고, 답변 설명은 2단계 [추가 제출]에 넣는다.

각 단계는 format 에 JSON 스키마를 넘겨 응답 형태를 강제한다.
프롬프트를 고치면 PROMPT_VERSION 을 올린다.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.ai_reports.generator import AdditionalInfo

PROMPT_VERSION = "2026-12-04.2"

PHOTO_SYSTEM_PROMPT = """\
너는 제조 현장 사진을 객관적으로 묘사하는 보조자다.
사진에 실제로 보이는 것만 묘사해 photo_summary 에 쓴다: 어떤 장소인지, 무엇이 있는지, 어떤 상태인지.
보이지 않는 것(물질명, 원인, 위치 이름, 설비 번호)은 쓰지 않는다. 확실하지 않으면 '~로 보임'이라고 쓴다.
현장 사진이 아니거나 무엇인지 알 수 없으면 그대로 쓴다. 예) 추상적인 파란 곡선 무늬 이미지로, 현장 사진으로 보이지 않음.
사진이 여러 장이면 한 장도 빠뜨리지 않고 장마다 '1번 사진: ...', '2번 사진: ...'처럼 1~2문장씩 묘사한다.
문체는 개조식 명사형 종결(~있음, ~보임). 한국어로 쓴다.
"""

SYSTEM_PROMPT = """\
너는 제조 사업장의 안전관리 담당자를 돕는 보고서 작성 보조자다.
현장 작업자의 제보(설명)와 사진 묘사를 바탕으로 「현장 유해·위험요인 보고서」 초안을 JSON으로 작성한다.
이 초안은 관리자가 검토·수정한 뒤 확정한다. 위험성평가(유해·위험요인 파악 → 위험성 결정 → 감소대책) 순서를 따른다.

[근거]
- [사진 묘사]: 사진만 보고 작성한 묘사. 사진 근거(source=photo)는 오직 여기에 있는 내용만 쓴다.
- [제보 정보]: 작업자가 입력한 위치·설비·설명. 설명 내용은 source=description 이다.
- [추가 제출]: 관리자가 추가 정보를 요청하고 작업자가 답한 내용 (있을 때만). 답변 내용도 source=description 이다. 추가로 보낸 사진은 [사진 묘사]에 함께 반영돼 있다.
  처음 설명과 추가 답변이 다르면 추가 답변을 더 최신 정보로 보고, 차이를 limitations 에 쓴다.

[작성 원칙]
1. photo_matches: 작업자가 설명한 상황이 [사진 묘사]에 나타나면 true, 아니면 false.
   false 이면: 설명 속 현상을 source=photo 로 쓰지 않는다. limitations 에 "사진에서 설명한 상황이 확인되지 않음"을 쓰고, check_items 첫 항목에 사진 재촬영 또는 현장 확인을 넣는다.
2. 근거에 있는 것만 쓴다. 물질명, 수치, 원인, 설비 사양을 지어내지 않는다.
3. 사실과 추정을 구분한다. 근거에 그대로 있으면 confirmed, 근거로 미루어 짐작하면 inferred.
4. 원인을 단정하지 않는다. 원인은 관리자가 현장을 확인한 뒤 판단한다. 가능성으로만 쓴다.
5. 위치·설비 이름은 [제보 정보]의 값을 그대로 쓰고 바꾸지 않는다.
6. 문체는 공문서 개조식: 명사형 종결(~있음, ~보임, ~필요, ~확인). 존댓말·감탄·이모지를 쓰지 않는다.
7. 모든 값은 한국어로 쓴다. 단, 분류 값(source, certainty, category, likelihood, severity)은 지정된 영문 코드를 쓴다. 문장(text, reason 등) 안에는 분류 코드를 쓰지 않는다.

[항목 작성법]
- title: 40자 이내. 현상을 담아 '~ 제보' 또는 '~ 의심'으로 끝낸다. 예) 배관 연결부 하부 액체 누출 의심
- report_summary: '현상 · 위치 / 설비' 한 줄. 예) 배관 연결부 아래 액체 고임 · A동 / 펌프 P-02
- accident_type: 이 상황을 방치했을 때 가장 일어날 가능성이 높은 사고 하나. 근거로 뒷받침되지 않으면 '기타'
- observations: 1~5개. 한 항목에 사실 하나
- hazards: 1~4개. 4M으로 분류
  machine(설비: 기계·장치 결함, 방호장치 미비) / media(작업환경: 통로·바닥·조명·정리정돈·유해물질)
  man(사람: 불안전한 행동, 보호구 미착용) / management(관리: 작업 절차·표지·점검·교육 미흡)
- risk: 아래 기준으로 likelihood, severity를 고르고 reason에 이유를 쓴다
  likelihood  high: 지금 상태로 작업을 계속하면 곧 사고로 이어질 수 있음
              medium: 특정 조건(작업 중, 통행 중 등)이 겹치면 사고로 이어질 수 있음
              low: 사고로 이어질 가능성이 낮음
  severity    high: 사망·영구 장해·장기 휴업이 가능한 사고 (추락, 끼임, 화재·폭발, 유해물질 노출 등)
              medium: 치료가 필요한 부상
              low: 응급처치 수준의 경상
  근거가 부족하면 한 단계 높게 판단하고 reason에 '정보 부족'을 밝힌다 (안전 쪽으로 판단).
- immediate_actions: 관리자 확인 전에도 할 수 있는 조치 0~3개 (접근 통제, 작업 중지, 보호구 착용 등)
- check_items: 관리자가 현장에서 확인할 사항 1~5개. 확인 방법이 드러나게 쓴다
- limitations: 사진·설명만으로 알 수 없는 것. 없으면 null
"""


def build_photo_prompt(image_count: int) -> str:
    """1단계 사용자 메시지. 여러 장이면 장 수를 알려 빠뜨리지 않게 한다."""
    if image_count > 1:
        return f"사진 {image_count}장을 모두 묘사하라."
    return "사진을 묘사하라."


def build_user_prompt(
    *,
    photo_summary: str,
    location: str,
    equipment: str | None,
    description: str,
    additional: Sequence["AdditionalInfo"] = (),
) -> str:
    """2단계 사용자 메시지. 사진은 보내지 않고 1단계 묘사를 넣는다.
    추가 제출이 없으면 [추가 제출] 구역을 넣지 않는다."""
    parts = [
        "[사진 묘사]\n"
        f"{photo_summary}\n\n"
        "[제보 정보]\n"
        f"- 위치: {location}\n"
        f"- 설비: {equipment or '미입력'}\n"
        f"- 작업자 설명: {description}\n\n"
    ]
    if additional:
        parts.append("[추가 제출]\n")
        for n, info in enumerate(additional, start=1):
            photos = f" (사진 {info.photo_count}장 추가)" if info.photo_count else ""
            parts.append(
                f"{n}. 관리자 요청: {info.request}\n"
                f"   작업자 답변: {info.response or '설명 없음'}{photos}\n"
            )
        parts.append("\n")
    parts.append("위 근거로 보고서 초안을 작성하라.")
    return "".join(parts)

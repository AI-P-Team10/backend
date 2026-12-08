"""AI 보고서 생성기 (VLM 호출).

서비스 코드는 `ReportGenerator` 인터페이스만 쓴다. 지금은 Ollama 구현 하나이고,
나중에 클라우드 LLM API 를 붙이면 구현체를 추가하고 `get_report_generator()`만 바꾼다.
테스트에서는 가짜 생성기로 바꿔 끼운다 (실제 모델을 부르지 않음).
"""

import base64
import io
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Annotated, Protocol, TypeVar

import anyio
import httpx
from annotated_types import MaxLen
from fastapi import Depends
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from pydantic import BaseModel, ValidationError

from app.ai_reports.prompt import (
    PHOTO_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_photo_prompt,
    build_user_prompt,
)
from app.ai_reports.schemas import (
    AiReportContent,
    AiReportDraft,
    PhotoDescription,
    raise_risk_if_uncertain,
)
from app.core.config import settings

register_heif_opener()  # Pillow 로 HEIC(아이폰 사진)도 열 수 있게

M = TypeVar("M", bound=BaseModel)

logger = logging.getLogger(__name__)

# 로그·ai_error 에 쓰는 단계 이름
STAGE_NAMES: dict[type[BaseModel], str] = {
    PhotoDescription: "사진 묘사",
    AiReportDraft: "보고서 작성",
}
# 형식 오류로 다시 시도할 때의 temperature. 같은 값이면 같은 반복에 다시 빠지기 쉽다
RETRY_TEMPERATURE = 0.6
# 사진 묘사 단계 출력 상한 = 기본 + 사진 수 × 장당
PHOTO_TOKENS_BASE = 200
PHOTO_TOKENS_PER_IMAGE = 400
# 반복 루프 감지: 응답 끝이 같은 구절(8~200자)의 연속 반복이면 출력 상한을 기다리지 않고 끊는다.
# 반복 부분이 REPEAT_MIN_SPAN 자 이상이고 최소 3번이어야 한다. 검사는 REPEAT_CHECK_EVERY 자마다
REPEAT_MIN_UNIT = 8
REPEAT_MAX_UNIT = 200
REPEAT_MIN_SPAN = 80
REPEAT_CHECK_EVERY = 40


class GenerationError(Exception):
    """생성 실패. 메시지는 reports.ai_error 에 저장된다."""


@dataclass
class AdditionalInfo:
    """추가 정보 요청 한 건과 작업자 답변."""

    request: str  # 관리자 요청 메시지
    response: str | None  # 작업자 답변 설명 (사진만 보냈으면 None)
    photo_count: int  # 답변 사진 중 VLM 에 보낸 수
    photo_omitted: int = 0  # 사진 수 제한(MAX_IMAGES)으로 보내지 못한 수


@dataclass
class ReportInput:
    images: list[bytes]  # 사진 바이트 (전처리 전). 원본 사진 다음에 추가 제출 사진
    location: str
    equipment: str | None
    description: str
    additional: list[AdditionalInfo] = field(default_factory=list)  # 추가 제출 (오래된 순)

    @property
    def original_photo_count(self) -> int:
        """images 중 원본 사진 수. 나머지는 추가 제출 사진이다 (additional 순서대로)."""
        return len(self.images) - sum(a.photo_count for a in self.additional)


class ReportGenerator(Protocol):
    model_name: str

    async def generate(self, data: ReportInput) -> AiReportContent: ...


def prepare_image(data: bytes, max_side: int) -> bytes:
    """VLM 입력용 사진: EXIF 회전 반영 → 긴 변 max_side 로 축소 → JPEG.
    휴대폰 원본(수 MB)을 그대로 보내면 느리고 메모리를 많이 쓴다. 원본 파일은 그대로 보관한다."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((max_side, max_side))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=85)
            return out.getvalue()
    except Exception as e:  # 손상·미지원 파일
        raise GenerationError(f"사진을 읽을 수 없습니다: {e}") from e


class OllamaReportGenerator:
    """Ollama /api/chat 호출. 응답 형태는 AiReportContent JSON 스키마로 강제하고 다시 검증한다."""

    def __init__(
        self,
        host: str,
        model: str,
        timeout: float,
        max_side: int,
        format_retries: int = 1,
        num_ctx: int = 0,
        num_predict: int = 0,
        presence_penalty: float = 0.0,
    ) -> None:
        self.host = host.rstrip("/")
        self.model_name = model
        self.timeout = timeout
        self.max_side = max_side
        self.format_retries = format_retries
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.presence_penalty = presence_penalty

    async def generate(self, data: ReportInput) -> AiReportContent:
        """2단계 호출 (prompt.py 참고): ① 사진만 보고 묘사 → ② 묘사 + 제보 정보로 보고서."""
        # 사진 디코딩·축소는 CPU 작업(장당 최대 수백 ms)이라 스레드에서 돌린다.
        # 이벤트 루프에서 돌리면 그동안 다른 API 요청이 모두 멈춘다
        images = [
            base64.b64encode(
                await anyio.to_thread.run_sync(prepare_image, i, self.max_side)
            ).decode()
            for i in data.images
        ]

        # ① 사진만. 작업자 설명을 보여주지 않는다
        logger.info(
            "VLM 입력: 사진 %d장 (원본 %d장), 사진 크기 합 %dKB",
            len(images),
            data.original_photo_count,
            sum(len(i) for i in images) * 3 // 4 // 1024,
        )
        photo = await self._chat(
            PhotoDescription,
            [
                {"role": "system", "content": PHOTO_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_photo_prompt(
                        data.original_photo_count, len(images) - data.original_photo_count
                    ),
                    "images": images,
                },
            ],
        )
        # ② 글만. 사진 근거는 ①의 묘사만 쓴다
        draft = await self._chat(
            AiReportDraft,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": build_user_prompt(
                        photo_summary=photo.photo_summary,
                        location=data.location,
                        equipment=data.equipment,
                        description=data.description,
                        additional=data.additional,
                        original_photo_count=data.original_photo_count,
                    ),
                },
            ],
        )
        return AiReportContent.model_validate(
            raise_risk_if_uncertain(draft).model_dump() | {"photo_summary": photo.photo_summary}
        )

    def _options(self, schema: type[BaseModel], attempt: int, image_count: int) -> dict:
        retry = attempt > 1
        options: dict = {
            # 보고서는 창의성보다 일관성. 다시 시도할 때는 같은 실패를 피하게 조금 높인다
            "temperature": RETRY_TEMPERATURE if retry else 0.2,
        }
        if self.num_ctx:
            options["num_ctx"] = self.num_ctx
        num_predict = self.num_predict
        if schema is PhotoDescription:
            # 사진 1장 묘사는 보통 100~150 토큰. 반복 루프에 빠져도 여기서 끊어 시간을 아낀다
            photo_limit = PHOTO_TOKENS_BASE + PHOTO_TOKENS_PER_IMAGE * image_count
            num_predict = min(num_predict, photo_limit) if num_predict else photo_limit
        if num_predict:
            options["num_predict"] = num_predict
        # 같은 말 되풀이 억제. 사진 묘사(자유 서술)는 항상, 보고서(JSON 키·용어 반복이 정상)는
        # 다시 시도할 때만 쓴다
        if self.presence_penalty and (schema is PhotoDescription or retry):
            options["presence_penalty"] = self.presence_penalty
        return options

    async def _chat(self, schema: type[M], messages: list[dict]) -> M:
        stage = STAGE_NAMES.get(schema, schema.__name__)
        image_count = sum(len(m.get("images", [])) for m in messages)
        attempts = 1 + self.format_retries
        # 형식이 어긋나는 경우가 드물게 있어 format_retries 번 더 시도한다.
        # 시간 초과는 다시 해도 비슷하게 걸리므로 바로 실패로 끝낸다 (뒤의 제보가 밀리지 않게)
        last_error = ""
        for attempt in range(1, attempts + 1):
            payload = {
                "model": self.model_name,
                # 받으면서 반복 루프를 감지해 중간에 끊으려고 스트리밍으로 받는다
                "stream": True,
                "format": schema.model_json_schema(),  # 응답을 이 JSON 형태로 강제
                "options": self._options(schema, attempt, image_count),
                "messages": messages,
            }
            started = time.monotonic()
            try:
                content, body, repeated = await self._stream(payload)
            except (httpx.TimeoutException, TimeoutError):
                logger.warning(
                    "VLM %s 시간 초과 (시도 %d/%d, %.0f초)",
                    stage,
                    attempt,
                    attempts,
                    time.monotonic() - started,
                )
                raise GenerationError(
                    f"{stage} 단계 VLM 응답 시간 초과 ({self.timeout:.0f}초)"
                ) from None
            except httpx.HTTPStatusError as e:
                # Ollama 오류 본문(메모리 부족, 모델 없음 등)을 그대로 남긴다
                detail = e.response.text[:300]
                logger.warning(
                    "VLM %s 호출 실패 (HTTP %d): %s", stage, e.response.status_code, detail
                )
                raise GenerationError(
                    f"{stage} 단계 VLM 호출 실패 (HTTP {e.response.status_code}): {detail}"
                ) from e
            except (httpx.HTTPError, ValueError) as e:  # 접속 실패, JSON 아닌 응답
                logger.warning("VLM %s 호출 실패: %r", stage, e)
                raise GenerationError(f"{stage} 단계 VLM 호출 실패: {e!r}") from e

            done_reason = "repeat" if repeated else body.get("done_reason")
            truncated = done_reason in ("length", "repeat")
            logger.info(
                "VLM %s 응답 (시도 %d/%d): %.1f초, done_reason=%s, 입력 %s토큰, 출력 %s토큰, %d자",
                stage,
                attempt,
                attempts,
                time.monotonic() - started,
                done_reason,
                body.get("prompt_eval_count"),
                body.get("eval_count"),
                len(content),
            )
            try:
                return parse_response(schema, content, truncated=truncated)
            except ValidationError as e:
                last_error = f"{stage} 형식 오류: {describe_errors(e)}"
                if done_reason == "length":
                    last_error += " (출력 길이 한도에 걸려 응답이 끊김)"
                elif repeated:
                    last_error += " (같은 말을 되풀이해 응답을 중간에 끊음)"
                logger.warning(
                    "VLM %s 형식 오류 (시도 %d/%d): %s\n"
                    "  오류 상세: %s\n  응답 앞: %r\n  응답 끝: %r",
                    stage,
                    attempt,
                    attempts,
                    last_error,
                    e.errors(include_url=False, include_context=False, include_input=False),
                    content[:300],
                    content[-300:],
                )
        raise GenerationError(last_error)

    async def _stream(self, payload: dict) -> tuple[str, dict, bool]:
        """/api/chat 스트리밍 응답을 모은다. 반환: (응답 글, 마지막 조각, 반복 루프로 끊었는지).

        반복 루프면 연결을 끊어 Ollama 생성도 멈춘다. 스트리밍은 httpx timeout 이 조각 사이
        간격에만 걸리므로, 호출 1번 전체에 self.timeout 을 따로 건다 (넘으면 TimeoutError)."""
        parts: list[str] = []
        last: dict = {}
        length = checked = 0
        with anyio.fail_after(self.timeout):
            async with (
                httpx.AsyncClient(timeout=self.timeout) as client,
                client.stream("POST", f"{self.host}/api/chat", json=payload) as res,
            ):
                if res.is_error:
                    await res.aread()  # 오류 본문을 e.response.text 로 읽을 수 있게
                    res.raise_for_status()
                async for line in res.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if chunk.get("error"):  # 생성 도중 Ollama 오류
                        raise ValueError(chunk["error"])
                    piece = (chunk.get("message") or {}).get("content") or ""
                    parts.append(piece)
                    last = chunk
                    length += len(piece)
                    if length - checked >= REPEAT_CHECK_EVERY:
                        checked = length
                        text = "".join(parts)
                        if (unit := find_repeat_loop(text)) is not None:
                            logger.warning("VLM 반복 루프 감지, %d자에서 끊음: %r", len(text), unit)
                            return text, last, True
        return "".join(parts), last, False


def find_repeat_loop(text: str) -> str | None:
    """text 끝이 같은 구절의 연속 반복(반복 루프)이면 그 구절을, 아니면 None.
    예) "... 확인되지 않음. 사진에서 확인되지 않음. 사진에서 확인되지 않음. 사진에서"
    구절 경계와 상관없이 끝부분이 주기적이면 잡는다. 공백·기호만 되풀이되는 것은 무시한다."""
    for unit in range(REPEAT_MIN_UNIT, REPEAT_MAX_UNIT + 1):
        span = unit * max(3, -(-REPEAT_MIN_SPAN // unit))  # 3번 이상, REPEAT_MIN_SPAN 자 이상
        if span > len(text):
            break
        tail = text[-span:]
        piece = tail[:unit]
        if tail == piece * (span // unit) and sum(c.isalnum() for c in piece) >= 4:
            return piece
    return None


# ---- 응답 해석: 쉽게 고칠 수 있는 형식 문제는 실패 대신 보정한다 ----

_ERROR_TEXT = {
    "json_invalid": "JSON 이 올바르지 않음(중간에 끊겼을 수 있음)",
    "missing": "값 없음",
    "string_too_long": "글자 수 초과",
    "too_long": "항목 수 초과",
    "too_short": "항목 부족",
    "enum": "허용되지 않는 값",
    "string_type": "문자열이 아님",
    "bool_type": "true/false 가 아님",
    "list_type": "목록이 아님",
    "model_type": "객체가 아님",
    "model_attributes_type": "객체가 아님",
}


def describe_errors(e: ValidationError, limit: int = 3) -> str:
    """검증 오류를 '필드: 이유' 로 요약한다.
    예) title: 글자 수 초과, hazards.0.category: 허용되지 않는 값"""
    parts = []
    for err in e.errors()[:limit]:
        loc = ".".join(str(x) for x in err["loc"]) or "응답 전체"
        parts.append(f"{loc}: {_ERROR_TEXT.get(err['type'], err['type'])}")
    if e.error_count() > limit:
        parts.append(f"외 {e.error_count() - limit}개")
    return ", ".join(parts)


def parse_response(schema: type[M], content: str, *, truncated: bool = False) -> M:
    """VLM 응답 JSON 을 schema 로 검증한다. 보정할 수 있는 것은 보정하고, 못 하면 ValidationError.

    - 사진 묘사가 끊겨 JSON 이 닫히지 않았으면(작은 모델이 같은 말을 반복하다 출력 상한에 걸림)
      끊기기 전까지의 묘사를 살린다
    - 사진 묘사에서 같은 문장이 되풀이되면 한 번만 남긴다
    - 최상위 문자열·목록이 길이 제한을 넘으면 잘라 쓴다 (제목 40자, 관찰 5개 등)
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        salvaged = _salvage_string(content, "photo_summary") if schema is PhotoDescription else None
        if not salvaged:
            return schema.model_validate_json(content)  # 원래 오류(json_invalid)로 실패
        logger.warning(
            "사진 묘사 응답이 끊겨 끊기기 전까지만 사용 (%d자, 출력 한도 도달=%s)",
            len(salvaged),
            truncated,
        )
        data = {"photo_summary": salvaged}
    if isinstance(data, dict):
        if schema is PhotoDescription and isinstance(data.get("photo_summary"), str):
            data["photo_summary"] = drop_repeats(data["photo_summary"])
        _fit_limits(schema, data)
    return schema.model_validate(data)


def _salvage_string(content: str, key: str) -> str | None:
    """끊긴 JSON 에서 key 의 문자열 값을 끊긴 곳까지 꺼낸다. 마지막 문장이 덜 끝났으면 버린다."""
    m = re.search(rf'"{key}"\s*:\s*"', content)
    if m is None:
        return None
    raw = content[m.end() :]
    # 끝에 덜 쓴 이스케이프(\, \u12 등)가 있을 수 있어 몇 글자까지 줄여 본다
    for cut in range(len(raw), max(len(raw) - 8, 0), -1):
        try:
            text = json.loads(f'"{raw[:cut]}"')
        except json.JSONDecodeError:
            continue
        sentences = _SENTENCE_END.split(text)
        last = sentences[-1].strip()
        if len(sentences) > 1 and last and not _COMPLETE.search(last):
            text = text[: text.rfind(sentences[-1])]  # 덜 끝난 마지막 문장 버림
        return drop_repeats(text).strip() or None
    return None


_SENTENCE_END = re.compile(r"(?<=[.!?。음임함])\s+|\n+")
_COMPLETE = re.compile(r"[.!?。음임함]$")
_SEGMENT = re.compile(r"(?<=[.!?。,])\s+")


def drop_repeats(text: str) -> str:
    """반복 루프를 걷어 낸다: 같은 줄이 다시 나오거나, 한 줄 안에서 바로 앞 몇 구절이
    되풀이되면 처음 것만 남긴다. 다른 사진 묘사에 같은 문장이 있는 것은 그대로 둔다."""
    lines: list[str] = []
    for line in text.split("\n"):
        kept: list[str] = []
        recent: list[str] = []  # 이 줄에서 마지막으로 남긴 구절 몇 개
        for seg in _SEGMENT.split(line):
            key = seg.strip().rstrip(".,。")
            if len(key) >= 4 and key in recent:
                continue
            kept.append(seg)
            recent = (recent + [key])[-3:]
        joined = " ".join(kept).rstrip(", ")
        if joined.strip() and joined in lines:
            continue
        lines.append(joined)
    return "\n".join(lines).strip()


def _fit_limits(schema: type[BaseModel], data: dict) -> None:
    """최상위 필드의 max_length 를 넘는 문자열·목록을 잘라 맞춘다."""
    for name, field_info in schema.model_fields.items():
        value = data.get(name)
        limit = next((m.max_length for m in field_info.metadata if isinstance(m, MaxLen)), None)
        if limit is None or not isinstance(value, str | list) or len(value) <= limit:
            continue
        logger.warning("VLM 응답 %s 길이 %d → %d 로 자름", name, len(value), limit)
        data[name] = value[:limit].rstrip() if isinstance(value, str) else value[:limit]


def get_report_generator() -> ReportGenerator:
    return OllamaReportGenerator(
        host=settings.OLLAMA_HOST,
        model=settings.OLLAMA_MODEL,
        timeout=settings.OLLAMA_TIMEOUT_SECONDS,
        max_side=settings.AI_IMAGE_MAX_SIDE,
        format_retries=settings.AI_FORMAT_RETRIES,
        num_ctx=settings.AI_NUM_CTX,
        num_predict=settings.AI_NUM_PREDICT,
        presence_penalty=settings.AI_PRESENCE_PENALTY,
    )


ReportGeneratorDep = Annotated[ReportGenerator, Depends(get_report_generator)]


async def ollama_status() -> dict[str, str]:
    """헬스체크용: Ollama 접속과 설정한 모델 설치 여부."""
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            res = await client.get(f"{settings.OLLAMA_HOST.rstrip('/')}/api/tags")
            res.raise_for_status()
    except httpx.HTTPError:
        return {"ollama": "unreachable", "model": settings.OLLAMA_MODEL}
    names = {m["name"] for m in res.json().get("models", [])}
    installed = settings.OLLAMA_MODEL in names
    return {
        "ollama": "ok",
        "model": settings.OLLAMA_MODEL,
        "model_installed": str(installed).lower(),
    }

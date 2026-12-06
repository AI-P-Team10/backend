"""AI 보고서 생성기 (VLM 호출).

서비스 코드는 `ReportGenerator` 인터페이스만 쓴다. 지금은 Ollama 구현 하나이고,
나중에 클라우드 LLM API 를 붙이면 구현체를 추가하고 `get_report_generator()`만 바꾼다.
테스트에서는 가짜 생성기로 바꿔 끼운다 (실제 모델을 부르지 않음).
"""

import base64
import io
from dataclasses import dataclass, field
from typing import Annotated, Protocol, TypeVar

import anyio
import httpx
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
        self, host: str, model: str, timeout: float, max_side: int, format_retries: int = 1
    ) -> None:
        self.host = host.rstrip("/")
        self.model_name = model
        self.timeout = timeout
        self.max_side = max_side
        self.format_retries = format_retries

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

    async def _chat(self, schema: type[M], messages: list[dict]) -> M:
        payload = {
            "model": self.model_name,
            "stream": False,
            "format": schema.model_json_schema(),  # 응답을 이 JSON 형태로 강제
            "options": {"temperature": 0.2},  # 보고서는 창의성보다 일관성
            "messages": messages,
        }
        # 형식이 어긋나는 경우가 드물게 있어 format_retries 번 더 시도한다.
        # 시간 초과는 다시 해도 비슷하게 걸리므로 바로 실패로 끝낸다 (뒤의 제보가 밀리지 않게)
        last_error = ""
        for _ in range(1 + self.format_retries):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    res = await client.post(f"{self.host}/api/chat", json=payload)
                    res.raise_for_status()
                return schema.model_validate_json(res.json()["message"]["content"])
            except ValidationError as e:
                last_error = f"보고서 형식 오류: {e.error_count()}개 항목"
            except httpx.TimeoutException:
                raise GenerationError(f"VLM 응답 시간 초과 ({self.timeout:.0f}초)") from None
            except httpx.HTTPError as e:
                raise GenerationError(f"VLM 호출 실패: {e!r}") from e
        raise GenerationError(last_error)


def get_report_generator() -> ReportGenerator:
    return OllamaReportGenerator(
        host=settings.OLLAMA_HOST,
        model=settings.OLLAMA_MODEL,
        timeout=settings.OLLAMA_TIMEOUT_SECONDS,
        max_side=settings.AI_IMAGE_MAX_SIDE,
        format_retries=settings.AI_FORMAT_RETRIES,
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

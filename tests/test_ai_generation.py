"""AI 보고서 생성 흐름 (가짜 생성기 사용 — 실제 VLM 은 부르지 않는다)."""

import io
import json
import re
from contextlib import asynccontextmanager

import anyio
import httpx
import pytest
from PIL import Image
from sqlalchemy import delete, select

import app.main as main
from app.ai_reports import generator as generator_module
from app.ai_reports import service as ai_service
from app.ai_reports.generator import GenerationError, OllamaReportGenerator, prepare_image
from app.ai_reports.models import AiReport, AiReportSource
from app.ai_reports.schemas import AiReportDraft, PhotoDescription
from app.ai_reports.service import generate_ai_report
from app.core.config import Settings, settings
from app.db.seed import seed
from app.files.models import File
from app.reports.models import AiStatus, Report, ReportStatus
from app.timeline.models import EventType, TimelineEvent
from tests.images import JPEG

WORKER_ID = 1


@pytest.fixture
async def seeded(db):
    await seed(db)


async def submit(bearer_headers, client) -> str:
    photo = (
        await client.post(
            "/api/v1/files",
            headers=bearer_headers(WORKER_ID),
            files={"file": ("p.jpg", JPEG, "image/jpeg")},
        )
    ).json()["id"]
    res = await client.post(
        "/api/v1/reports",
        headers=bearer_headers(WORKER_ID),
        json={
            "file_ids": [photo],
            "location": "A동 / 생산 1구역",
            "equipment": "펌프 P-02",
            "description": "배관 연결부 아래에 액체가 고여요.",
        },
    )
    assert res.status_code == 201
    assert res.json()["ai_status"] == "pending"  # 응답 시점에는 아직 생성 전
    return res.json()["id"]


async def events(db, report: Report) -> list[EventType]:
    rows = await db.scalars(
        select(TimelineEvent).where(TimelineEvent.report_id == report.id).order_by(TimelineEvent.id)
    )
    return [e.type for e in rows]


async def test_ai_report_generated_after_submit(bearer_headers, client, db, generator, seeded):
    code = await submit(bearer_headers, client)

    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.SUCCEEDED
    assert report.title == "배관 연결부 하부 액체 누출 의심"  # AI 보고서 제목으로 갱신

    ai = await db.scalar(select(AiReport).where(AiReport.report_id == report.id))
    assert ai.version == 1
    assert ai.source == AiReportSource.AI
    assert ai.model == "fake-vlm"
    assert ai.content["risk"]["level"] == "medium"  # 서버 계산값까지 저장

    # 생성기에 제보 정보와 사진이 그대로 전달된다
    sent = generator.calls[0]
    assert sent.location == "A동 / 생산 1구역"
    assert sent.equipment == "펌프 P-02"
    assert sent.images == [JPEG]

    assert await events(db, report) == [EventType.SUBMITTED, EventType.AI_REPORT_GENERATED]

    detail = (await client.get(f"/api/v1/reports/{code}", headers=bearer_headers(WORKER_ID))).json()
    assert detail["ai_status"] == "succeeded"
    assert detail["latest_ai_report"]["version"] == 1
    assert detail["times"]["ai_generated_at"] is not None


async def test_ai_report_failure_recorded(bearer_headers, client, db, generator, seeded):
    generator.error = "VLM 응답 시간 초과 (180초)"

    code = await submit(bearer_headers, client)

    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "VLM 응답 시간 초과 (180초)"
    assert report.title == "배관 연결부 아래에 액체가 고여요."  # 임시 제목 유지
    assert await db.scalar(select(AiReport).where(AiReport.report_id == report.id)) is None
    assert await events(db, report) == [EventType.SUBMITTED, EventType.AI_REPORT_FAILED]


async def test_slow_generation_times_out(
    bearer_headers, client, db, generator, seeded, monkeypatch
):
    """한 건이 전체 제한 시간을 넘기면 실패로 끝내고 lock 을 놓는다 (뒤의 제보가 밀리지 않게)."""
    monkeypatch.setattr(settings, "AI_TOTAL_TIMEOUT_SECONDS", 1)
    generator.delay = 5

    code = await submit(bearer_headers, client)

    report = await db.scalar(select(Report).where(Report.code == code))
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "AI 보고서 생성 시간 초과 (1초)"
    assert await events(db, report) == [EventType.SUBMITTED, EventType.AI_REPORT_FAILED]


def test_total_timeout_defaults_to_two_steps():
    assert Settings(OLLAMA_TIMEOUT_SECONDS=600).ai_total_timeout == 1200
    assert (
        Settings(OLLAMA_TIMEOUT_SECONDS=600, AI_TOTAL_TIMEOUT_SECONDS=300).ai_total_timeout == 300
    )


def ollama_stub(monkeypatch, reply):
    """generator 모듈의 httpx.AsyncClient 를 가짜 응답으로 바꾸고 호출 횟수를 센다."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return reply(request)

    real = httpx.AsyncClient

    def client(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(generator_module.httpx, "AsyncClient", client)
    return calls


@pytest.mark.parametrize("retries", [0, 1, 2])
async def test_format_error_retries_are_configurable(monkeypatch, retries):
    calls = ollama_stub(
        monkeypatch, lambda _: httpx.Response(200, json={"message": {"content": "{}"}})
    )
    gen = OllamaReportGenerator(
        "http://ollama", "m", timeout=5, max_side=64, format_retries=retries
    )

    with pytest.raises(GenerationError, match="사진 묘사 형식 오류: photo_summary: 값 없음"):
        await gen._chat(PhotoDescription, [])
    assert len(calls) == 1 + retries


async def test_timeout_is_not_retried(monkeypatch):
    def slow(request):
        raise httpx.ReadTimeout("timeout", request=request)

    calls = ollama_stub(monkeypatch, slow)
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64, format_retries=2)

    with pytest.raises(GenerationError, match="시간 초과"):
        await gen._chat(PhotoDescription, [])
    assert len(calls) == 1


async def test_missing_photo_file_fails_generation(bearer_headers, client, db, storage, seeded):
    code = await submit(bearer_headers, client)
    # 이미 생성된 제보를 pending 으로 되돌리고 사진 파일을 지운 뒤 다시 생성

    report = await db.scalar(select(Report).where(Report.code == code))
    report.ai_status = AiStatus.PENDING
    photo = await db.scalar(select(File).where(File.report_id == report.id))
    await storage.delete(photo.path)
    await db.flush()

    calls = []

    class Spy:
        model_name = "spy"

        async def generate(self, data):
            calls.append(data)

    @asynccontextmanager
    async def session():
        yield db

    await generate_ai_report(report.id, session_factory=session, generator=Spy(), storage=storage)

    assert calls == []  # 사진이 없으면 VLM 을 부르지 않는다
    assert report.ai_status == AiStatus.FAILED
    assert "사진 파일이 없습니다" in report.ai_error


def make_photo(width: int, height: int, orientation: int | None = None) -> bytes:
    img = Image.new("RGB", (width, height), "white")
    out = io.BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    img.save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_prepare_image_resizes_and_applies_exif_rotation():
    # 6 = 90도 회전 (세로로 찍은 휴대폰 사진)
    data = prepare_image(make_photo(3000, 2000, orientation=6), max_side=1024)

    with Image.open(io.BytesIO(data)) as img:
        assert img.format == "JPEG"
        assert img.size == (683, 1024)


def test_prepare_image_rejects_broken_file():
    with pytest.raises(GenerationError):
        prepare_image(b"not an image", max_side=1024)


# ── 실패해도 pending 에 멈추지 않는다 ──────────────────────


async def reset_to_pending(db, code: str) -> Report:
    """이미 생성된 제보를 다시 생성 대기 상태로 되돌린다 (commit 해서 롤백 기준점을 만든다)."""
    report = await db.scalar(select(Report).where(Report.code == code))
    report.ai_status = AiStatus.PENDING
    await db.commit()
    return report


def session_of(db):
    @asynccontextmanager
    async def session():
        yield db

    return session


async def test_save_failure_marks_failed(
    bearer_headers, client, db, generator, storage, seeded, monkeypatch
):
    code = await submit(bearer_headers, client)
    report = await reset_to_pending(db, code)

    real_add_event = ai_service.add_event

    async def broken_add_event(db, **kwargs):
        if kwargs["type"] == EventType.AI_REPORT_GENERATED:
            raise RuntimeError("DB 저장 실패 흉내")
        return await real_add_event(db, **kwargs)

    monkeypatch.setattr(ai_service, "add_event", broken_add_event)

    await generate_ai_report(
        report.id, session_factory=session_of(db), generator=generator, storage=storage
    )

    await db.refresh(report)
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "AI 보고서를 저장하지 못했습니다."
    versions = await db.scalars(select(AiReport.version).where(AiReport.report_id == report.id))
    assert list(versions) == [1]  # 저장하다 만 v2 는 롤백됨
    assert (await events(db, report))[-1] == EventType.AI_REPORT_FAILED


async def test_regeneration_discarded_when_done(
    bearer_headers, client, db, generator, storage, seeded
):
    """다시 생성하는 동안 조치가 완료되면 결과를 버리고 완료 당시 버전(v1)을 유지한다."""
    code = await submit(bearer_headers, client)
    report = await reset_to_pending(db, code)
    report.status = ReportStatus.DONE
    report.title = "완료 당시 제목"
    await db.commit()

    await generate_ai_report(
        report.id, session_factory=session_of(db), generator=generator, storage=storage
    )

    await db.refresh(report)
    assert report.ai_status == AiStatus.SUCCEEDED
    assert report.title == "완료 당시 제목"
    versions = await db.scalars(select(AiReport.version).where(AiReport.report_id == report.id))
    assert list(versions) == [1]
    assert (await events(db, report))[-1] == EventType.AI_REPORT_GENERATED  # v1 이벤트뿐
    assert (await events(db, report)).count(EventType.AI_REPORT_GENERATED) == 1


async def test_first_generation_saved_even_when_done(
    bearer_headers, client, db, generator, storage, seeded
):
    """첫 생성은 조치가 먼저 완료됐어도 저장한다 (버리면 AI 보고서가 영영 없다)."""
    code = await submit(bearer_headers, client)
    report = await reset_to_pending(db, code)
    await db.execute(delete(AiReport).where(AiReport.report_id == report.id))
    report.status = ReportStatus.DONE
    await db.commit()

    await generate_ai_report(
        report.id, session_factory=session_of(db), generator=generator, storage=storage
    )

    await db.refresh(report)
    assert report.ai_status == AiStatus.SUCCEEDED
    versions = await db.scalars(select(AiReport.version).where(AiReport.report_id == report.id))
    assert list(versions) == [1]


async def test_read_failure_marks_failed(bearer_headers, client, db, generator, storage, seeded):
    code = await submit(bearer_headers, client)
    report = await reset_to_pending(db, code)
    opened = 0

    @asynccontextmanager
    async def flaky_session():
        nonlocal opened
        opened += 1
        if opened == 1:  # 1단계(입력 읽기)에서 DB 연결 실패
            raise ConnectionError("DB 연결 실패 흉내")
        yield db

    await generate_ai_report(
        report.id, session_factory=flaky_session, generator=generator, storage=storage
    )

    await db.refresh(report)
    assert report.ai_status == AiStatus.FAILED
    assert report.ai_error == "AI 보고서 입력을 읽지 못했습니다."
    assert len(generator.calls) == 1  # 제출 때 한 번뿐, 이번에는 VLM 을 부르지 않음


async def test_resume_continues_after_one_failure(db, monkeypatch):
    """재시작 복구: 한 건이 실패해도 나머지 제보는 계속 생성한다."""
    done = []

    async def fake_pending(_db):
        return [1, 2, 3]

    async def fake_generate(report_id, **_kwargs):
        if report_id == 1:
            raise RuntimeError("생성 실패 흉내")
        done.append(report_id)

    monkeypatch.setattr(main, "SessionLocal", session_of(db))
    monkeypatch.setattr(main, "pending_report_ids", fake_pending)
    monkeypatch.setattr(main, "generate_ai_report", fake_generate)

    await main._resume_pending_ai_reports()

    assert done == [2, 3]


def draft_json(**overrides) -> dict:
    return {
        "photo_matches": True,
        "title": "배관 누액 의심",
        "report_summary": "누액 · A동 / 펌프",
        "accident_type": "기타",
        "observations": [{"text": "액체 고임", "source": "photo", "certainty": "confirmed"}],
        "hazards": [{"category": "machine", "text": "미끄러짐"}],
        "risk": {"likelihood": "medium", "severity": "medium", "reason": "이유"},
        "immediate_actions": [],
        "check_items": ["누액 위치 확인"],
        "limitations": None,
    } | overrides


def ollama_reply(content: str, done_reason: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "message": {"content": content},
            "done_reason": done_reason,
            "prompt_eval_count": 10,
            "eval_count": 20,
        },
    )


def test_parse_response_clips_too_long_title_and_lists():
    """작은 모델이 제목 40자, 목록 개수 제한을 넘겨도 실패하지 않고 잘라 쓴다."""
    obs = {"text": "관찰", "source": "photo", "certainty": "confirmed"}
    content = json.dumps(
        draft_json(title="가" * 60, observations=[obs] * 7, check_items=["확인"] * 9)
    )

    draft = generator_module.parse_response(AiReportDraft, content)

    assert len(draft.title) == 40
    assert len(draft.observations) == 5
    assert len(draft.check_items) == 5


async def test_truncated_photo_summary_is_salvaged(monkeypatch):
    """사진 묘사가 같은 말을 반복하다 출력 상한에 끊겨도 끊기기 전까지 살려 쓴다 (R-021 사례)."""
    content = (
        '{"photo_summary": "1번 사진(제보): 클램프 주변에 녹이 있음. 볼트가 느슨해 보임. '
        "볼트가 느슨해 보임. 볼트가 느슨해 보임. 볼트가 느슨"
    )
    calls = ollama_stub(monkeypatch, lambda _: ollama_reply(content, "length"))
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64, format_retries=1)

    photo = await gen._chat(PhotoDescription, [])

    assert photo.photo_summary == "1번 사진(제보): 클램프 주변에 녹이 있음. 볼트가 느슨해 보임."
    assert len(calls) == 1


async def test_truncated_report_names_field_and_cause(monkeypatch, caplog):
    """보고서 JSON 이 끊기면 다시 시도하고, 실패 메시지·로그에 단계·이유·응답 일부를 남긴다."""
    calls = ollama_stub(
        monkeypatch, lambda _: ollama_reply('{"photo_matches": true, "ti', "length")
    )
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64, format_retries=1)

    with pytest.raises(GenerationError) as e:
        await gen._chat(AiReportDraft, [])

    assert str(e.value) == (
        "보고서 작성 형식 오류: 응답 전체: JSON 이 올바르지 않음(중간에 끊겼을 수 있음)"
        " (출력 길이 한도에 걸려 응답이 끊김)"
    )
    assert len(calls) == 2
    assert "done_reason=length" in caplog.text
    assert '{"photo_matches": true, "ti' in caplog.text


async def test_options_and_retry_temperature(monkeypatch):
    """컨텍스트·출력 상한을 넘긴다. 사진 묘사는 사진 수만큼만 출력하고 반복을 억제하며,
    보고서는 다시 시도할 때만 반복을 억제하고 temperature 를 올린다."""
    calls = ollama_stub(monkeypatch, lambda _: ollama_reply("{}"))
    gen = OllamaReportGenerator(
        "http://ollama",
        "m",
        timeout=5,
        max_side=64,
        format_retries=1,
        num_ctx=8192,
        num_predict=2048,
        presence_penalty=1.5,
    )

    with pytest.raises(GenerationError):
        await gen._chat(PhotoDescription, [{"role": "user", "images": ["a", "b"]}])
    with pytest.raises(GenerationError):
        await gen._chat(AiReportDraft, [])

    photo, photo_retry, report, report_retry = [json.loads(c.content)["options"] for c in calls]
    assert photo == {
        "temperature": 0.2,
        "num_ctx": 8192,
        "num_predict": 200 + 400 * 2,
        "presence_penalty": 1.5,
    }
    assert photo_retry["temperature"] == generator_module.RETRY_TEMPERATURE
    assert report == {"temperature": 0.2, "num_ctx": 8192, "num_predict": 2048}
    assert report_retry == {
        "temperature": generator_module.RETRY_TEMPERATURE,
        "num_ctx": 8192,
        "num_predict": 2048,
        "presence_penalty": 1.5,
    }


async def test_ollama_error_body_is_kept(monkeypatch):
    """Ollama 가 오류(메모리 부족 등)를 돌려주면 본문을 ai_error 에 남긴다."""
    ollama_stub(
        monkeypatch,
        lambda _: httpx.Response(500, json={"error": "model requires more system memory"}),
    )
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64)

    with pytest.raises(
        GenerationError, match="사진 묘사 단계 VLM 호출 실패 \\(HTTP 500\\).*memory"
    ):
        await gen._chat(PhotoDescription, [])


def ollama_stream(pieces: list[str], done_reason: str = "stop") -> httpx.Response:
    """Ollama 스트리밍 응답(NDJSON): 조각마다 한 줄, 마지막 줄에 done_reason·토큰 수."""
    lines = [json.dumps({"message": {"content": p}, "done": False}) for p in pieces]
    lines.append(
        json.dumps(
            {
                "message": {"content": ""},
                "done": True,
                "done_reason": done_reason,
                "prompt_eval_count": 10,
                "eval_count": len(pieces),
            }
        )
    )
    return httpx.Response(200, content="\n".join(lines).encode())


def test_find_repeat_loop_detects_tail_repetition():
    unit = "사진에서 확인한 관찰은 확인되지 않음. "
    assert generator_module.find_repeat_loop("사진 묘사. " + unit * 4) == unit
    # 반복 구절 중간에서 검사해도 잡는다
    found = generator_module.find_repeat_loop("앞부분 " + "볼트가 느슨해 보임. " * 8 + "볼트가")
    assert found is not None and found in "볼트가 느슨해 보임. " * 2


@pytest.mark.parametrize(
    "text",
    [
        # 정상 보고서 JSON: 키·값 형태가 비슷하게 되풀이돼도 내용이 달라 반복이 아니다
        json.dumps(draft_json(), ensure_ascii=False, indent=2),
        "볼트가 느슨해 보임. " * 2,  # 2번은 아직 루프로 보지 않는다
        '{"a": [' + "        " * 20,  # 공백만 되풀이
        "----------" * 20,  # 기호만 되풀이
    ],
)
def test_find_repeat_loop_ignores_normal_text(text):
    assert generator_module.find_repeat_loop(text) is None


async def test_streamed_reply_is_joined(monkeypatch):
    """스트리밍 조각을 이어 붙여 해석하고, 요청은 stream=true 로 보낸다."""
    content = json.dumps(draft_json(), ensure_ascii=False)
    pieces = [content[i : i + 7] for i in range(0, len(content), 7)]
    calls = ollama_stub(monkeypatch, lambda _: ollama_stream(pieces))
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64)

    draft = await gen._chat(AiReportDraft, [])

    assert draft.title == draft_json()["title"]
    assert json.loads(calls[0].content)["stream"] is True


async def test_repeat_loop_is_cut_and_retried(monkeypatch, caplog):
    """보고서가 같은 말을 되풀이하면 출력 상한까지 기다리지 않고 끊고 다시 시도한다 (R-024 사례)."""
    looping = ['{"photo_matches": true, "title": "녹', '", "limitations": "']
    looping += ["사진에서 확인한 관찰은 확인되지 않음. "] * 500
    replies = iter([ollama_stream(looping, "length"), ollama_reply(json.dumps(draft_json()))])
    calls = ollama_stub(monkeypatch, lambda _: next(replies))
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64, format_retries=1)

    draft = await gen._chat(AiReportDraft, [])

    assert draft.title == draft_json()["title"]
    assert len(calls) == 2
    assert "반복 루프 감지" in caplog.text
    assert "done_reason=repeat" in caplog.text
    # 500번 반복 전체가 아니라 몇 번 만에 끊었다
    cut = int(re.search(r"반복 루프 감지, (\d+)자에서 끊음", caplog.text).group(1))
    assert cut < 200


async def test_repeat_loop_error_message(monkeypatch):
    looping = ['{"photo_matches": true, "title": "', *["같은 말 반복함. "] * 100]
    ollama_stub(monkeypatch, lambda _: ollama_stream(looping))
    gen = OllamaReportGenerator("http://ollama", "m", timeout=5, max_side=64, format_retries=0)

    with pytest.raises(GenerationError, match="같은 말을 되풀이해 응답을 중간에 끊음"):
        await gen._chat(AiReportDraft, [])


async def test_total_call_timeout_applies_to_stream(monkeypatch):
    """스트리밍은 조각이 조금씩 계속 와도 호출 1번 전체 시간이 timeout 을 넘으면 실패한다."""

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            for i in range(100):
                await anyio.sleep(0.05)
                yield (json.dumps({"message": {"content": f"조각{i} "}}) + "\n").encode()

    ollama_stub(monkeypatch, lambda _: httpx.Response(200, stream=SlowStream()))
    gen = OllamaReportGenerator("http://ollama", "m", timeout=0.3, max_side=64)

    with pytest.raises(GenerationError, match="시간 초과"):
        await gen._chat(AiReportDraft, [])

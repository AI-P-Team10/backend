import io
import time
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings, settings
from app.db.seed import seed
from app.files.models import File, FileKind
from app.files.service import attach_files, delete_orphan_files, detect_image_mime, file_url
from app.reports.models import Report
from tests.images import JPEG, PNG, WEBP

WORKER_ID = 1  # 김현장 (R-001 제보자)

HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 100


@pytest.fixture
async def seeded(db):
    await seed(db)


@pytest.mark.parametrize(
    ("data", "mime"),
    [(JPEG, "image/jpeg"), (PNG, "image/png"), (WEBP, "image/webp"), (HEIC, "image/heic")],
)
def test_detect_image_mime(data, mime):
    assert detect_image_mime(data) == mime


def test_detect_image_mime_rejects_non_image():
    assert detect_image_mime(b"%PDF-1.7 ...") is None
    assert detect_image_mime(b"") is None


async def test_upload_file(bearer_headers, client, db, storage, seeded):
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.jpg", JPEG, "image/jpeg")},
    )

    assert res.status_code == 201
    body = res.json()
    assert body["url"].startswith(f"/files/{body['id']}?exp=")
    assert body["mime"] == "image/jpeg"
    assert body["size"] == len(JPEG)

    file = await db.scalar(select(File).where(File.id == body["id"]))
    assert file.uploader_id == 1
    assert file.report_id is None
    assert file.path.endswith(".jpg")
    assert await storage.read(file.path) == JPEG


async def test_upload_uses_signature_not_content_type(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.jpg", PNG, "image/jpeg")},
    )

    assert res.status_code == 201
    assert res.json()["mime"] == "image/png"


async def test_upload_unsupported_file(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("a.jpg", b"not an image", "image/jpeg")},
    )

    assert res.status_code == 415
    assert res.json()["error"]["code"] == "UNSUPPORTED_FILE"


@pytest.mark.parametrize("data", [JPEG[:-40], JPEG[:4] + b"\x00" * 100, PNG[:20]])
async def test_upload_broken_image_rejected(bearer_headers, client, seeded, data):
    """앞부분(시그니처)만 맞고 내용이 깨진 사진은 업로드할 때 거부한다."""
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.jpg", data, "image/jpeg")},
    )

    assert res.status_code == 415
    assert res.json()["error"]["code"] == "UNSUPPORTED_FILE"


async def test_upload_webp(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.webp", WEBP, "image/webp")},
    )

    assert res.status_code == 201
    assert res.json()["mime"] == "image/webp"


async def test_upload_too_large(bearer_headers, client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE", 50)

    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.jpg", JPEG, "image/jpeg")},
    )

    assert res.status_code == 413
    assert res.json()["error"]["code"] == "FILE_TOO_LARGE"


async def test_upload_without_file(bearer_headers, client, seeded):
    res = await client.post("/api/v1/files", headers=bearer_headers(WORKER_ID))

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_upload_requires_login(client, seeded):
    res = await client.post("/api/v1/files", files={"file": ("photo.jpg", JPEG, "image/jpeg")})

    assert res.status_code == 401


# ── 사진 보기 (서명 URL) ──────────────────────────────────


async def _upload(bearer_headers, client) -> dict:
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("photo.jpg", JPEG, "image/jpeg")},
    )
    return res.json()


async def test_view_file_with_signed_url_without_login(bearer_headers, client, seeded):
    uploaded = await _upload(bearer_headers, client)

    # 응답의 url 앞에 /api/v1 만 붙여서 요청한다. 인증 헤더 없음 (<img src> 와 같은 상황)
    res = await client.get(f"/api/v1{uploaded['url']}")

    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert res.content == JPEG


def test_signed_url_is_stable_within_ttl_window():
    # 같은 TTL 구간 안에서는 주소가 같아야 브라우저 캐시가 동작한다
    ttl = settings.FILE_URL_TTL_SECONDS
    base = 1_000 * ttl
    assert file_url(1, now=base + 1) == file_url(1, now=base + ttl - 1)
    assert file_url(1, now=base + 1) != file_url(1, now=base + ttl + 1)


async def test_tampered_signature_rejected(bearer_headers, client, seeded):
    uploaded = await _upload(bearer_headers, client)
    other_id = uploaded["id"] + 1
    # 다른 파일 id 에 같은 서명을 붙여도 통과하면 안 된다
    tampered = uploaded["url"].replace(f"/files/{uploaded['id']}?", f"/files/{other_id}?")

    res = await client.get(f"/api/v1{tampered}")

    assert res.status_code == 403
    assert res.json()["error"]["code"] == "FORBIDDEN"


async def test_expired_url_rejected(bearer_headers, client, seeded):
    uploaded = await _upload(bearer_headers, client)
    # 과거 시각 기준으로 만든 주소 = 이미 만료된 주소 (서명 자체는 올바름)
    expired = file_url(uploaded["id"], now=time.time() - 3 * settings.FILE_URL_TTL_SECONDS)

    res = await client.get(f"/api/v1{expired}")

    assert res.status_code == 403


async def test_missing_signature_rejected(bearer_headers, client, seeded):
    uploaded = await _upload(bearer_headers, client)

    res = await client.get(f"/api/v1/files/{uploaded['id']}")

    assert res.status_code == 400
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_file_not_found(client, seeded):
    res = await client.get(f"/api/v1{file_url(99999)}")

    assert res.status_code == 404


async def test_file_missing_in_storage(client, db, seeded):
    # 시드 사진은 DB 행만 있고 실제 파일은 없다
    photo = await db.scalar(select(File).where(File.path == "seed/report-1.jpg"))

    res = await client.get(f"/api/v1{file_url(photo.id)}")

    assert res.status_code == 404


async def test_report_detail_photo_url_is_viewable(bearer_headers, client, db, storage, seeded):
    # 제보 상세가 내려준 사진 주소로 바로 볼 수 있어야 한다 (권한 검사는 상세 API 에서)
    photo = await db.scalar(select(File).where(File.path == "seed/report-1.jpg"))
    await storage.save(photo.path, JPEG)

    detail = (await client.get("/api/v1/reports/R-001", headers=bearer_headers(WORKER_ID))).json()
    res = await client.get(f"/api/v1{detail['photo']['url']}")

    assert res.status_code == 200
    assert res.content == JPEG


# ── HEIC 변환, 잘못된 서명, 비밀키 ─────────────────────────


def make_heic() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(out, format="HEIF")
    return out.getvalue()


async def test_heic_upload_is_stored_as_jpeg(bearer_headers, client, db, storage, seeded):
    """아이폰 HEIC 는 크롬 등 브라우저 <img> 에서 안 보여서 JPEG 로 바꿔 저장한다."""
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("IMG_0001.heic", make_heic(), "image/heic")},
    )

    assert res.status_code == 201
    assert res.json()["mime"] == "image/jpeg"
    file = await db.get(File, res.json()["id"])
    assert file.path.endswith(".jpg")
    assert file.size == len(await storage.read(file.path))

    viewed = await client.get(f"/api/v1{res.json()['url']}")
    assert viewed.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(viewed.content)) as img:
        assert img.format == "JPEG" and img.size == (40, 30)


async def test_broken_heic_rejected(bearer_headers, client, seeded):
    res = await client.post(
        "/api/v1/files",
        headers=bearer_headers(WORKER_ID),
        files={"file": ("x.heic", HEIC, "image/heic")},
    )

    assert res.status_code == 415
    assert res.json()["error"]["code"] == "UNSUPPORTED_FILE"


async def test_non_ascii_signature_rejected_not_500(bearer_headers, client, seeded):
    uploaded = await _upload(bearer_headers, client)

    res = await client.get(f"/api/v1/files/{uploaded['id']}?exp=9999999999&sig=한글")

    assert res.status_code == 403


def test_deploy_refuses_dev_file_url_secret():
    with pytest.raises(ValidationError, match="FILE_URL_SECRET"):
        Settings(ENV="production")
    with pytest.raises(ValidationError, match="FILE_URL_SECRET"):
        Settings(ENV="production", FILE_URL_SECRET="short")

    assert Settings(ENV="production", FILE_URL_SECRET="x" * 32).ENV == "production"
    assert Settings(ENV="local").FILE_URL_SECRET  # 로컬은 개발용 기본값 허용


# ── 연결되지 않은 사진 정리 ─────────────────────────────────


async def upload(bearer_headers, client) -> int:
    return (await _upload(bearer_headers, client))["id"]


async def test_delete_orphan_files(bearer_headers, client, db, storage, seeded):
    old_id, new_id, linked_id = [await upload(bearer_headers, client) for _ in range(3)]
    old, linked = await db.get(File, old_id), await db.get(File, linked_id)
    now = datetime.now(UTC)
    old.created_at = linked.created_at = now - timedelta(hours=settings.ORPHAN_FILE_TTL_HOURS + 1)
    linked.report_id = (await db.scalar(select(Report).where(Report.code == "R-001"))).id
    await db.commit()
    old_path = old.path

    assert await delete_orphan_files(db, storage, now=now) == 1

    db.expunge_all()
    assert await db.get(File, old_id) is None
    assert await storage.read(old_path) is None
    assert await db.get(File, new_id) is not None  # 아직 시간이 안 지남
    assert await db.get(File, linked_id) is not None  # 제보에 연결됨
    assert await delete_orphan_files(db, storage, now=now) == 0


def test_attach_files_sets_kind_and_order():
    files = [File(path="a"), File(path="b")]

    attach_files(files, action_id=7)

    assert [(f.action_id, f.kind, f.sort_order) for f in files] == [
        (7, FileKind.ACTION, 0),
        (7, FileKind.ACTION, 1),
    ]
    with pytest.raises(ValueError):
        attach_files(files, report_id=1, action_id=7)

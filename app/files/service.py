"""사진 업로드·조회 로직.

전체 흐름
  1) 업로드   POST /files (로그인 필요)
       → 형식·크기 검사, 디코딩 확인 → 저장소에 저장 → files 행 생성 (아직 어떤 제보에도 연결 안 됨)
       → { id, url } 반환
  2) 연결     POST /reports 등에서 file_ids 를 받아 files.report_id 등을 채운다 (각 API 담당)
  3) 주소     제보 상세 등 사진을 보여주는 API가 권한 검사를 한 뒤 file_url(id) 로 서명 URL을 만든다
  4) 조회     GET /files/{id}?exp=&sig= (로그인 불필요)
       → 서명·만료만 확인하고 사진을 돌려준다. 프론트는 <img src> 에 그대로 넣으면 된다.
  5) 정리     2)까지 가지 않은 사진(제출 취소 등)은 ORPHAN_FILE_TTL_HOURS 뒤에 지운다
       (delete_orphan_files, main.py 에서 주기적으로 실행)

즉 "누가 볼 수 있나"는 3)에서 결정되고, 4)는 그 주소를 받은 사람인지만 확인한다.
"""

import hashlib
import hmac
import io
import logging
import time
import uuid
from datetime import datetime, timedelta

import anyio
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, ErrorCode
from app.core.schemas import KST
from app.files.models import File, FileKind
from app.files.storage import Storage
from app.users.models import User

# 허용 형식: MIME → 저장 확장자. HEIC 는 업로드할 때 JPEG 로 바꿔 저장한다 (heic_to_jpeg)
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
}
register_heif_opener()  # Pillow 로 HEIC 를 열 수 있게

logger = logging.getLogger(__name__)

_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


# ── 서명 URL ──────────────────────────────────────────────
# 사진 주소에 만료 시각(exp)과 서명(sig)을 붙여서, <img src> 처럼 인증 헤더 없이도 볼 수 있게 한다.
# 권한 검사는 주소를 내려주는 API(제보 상세 등)에서 이미 끝났으므로, 사진 요청은 서명만 확인한다.


def _sign(file_id: int, exp: int) -> str:
    """서버 비밀키로 '파일 id + 만료 시각'에 서명한다. 비밀키를 모르면 같은 값을 만들 수 없어서
    exp 를 늘리거나 id 를 바꾸면 서명이 맞지 않는다."""
    msg = f"{file_id}:{exp}".encode()
    return hmac.new(settings.FILE_URL_SECRET.encode(), msg, hashlib.sha256).hexdigest()[:32]


def file_url(file_id: int, now: float | None = None) -> str:
    """응답에 넣는 사진 주소. 클라이언트는 앞에 API base URL(/api/v1)만 붙이면 된다.

    만료 시각을 TTL 단위로 맞춰서, 같은 구간 안에서는 주소가 같다 → 브라우저 캐시가 동작한다.
    """
    ttl = settings.FILE_URL_TTL_SECONDS
    now = time.time() if now is None else now
    # 예: ttl=1시간, 지금 10:20 → exp=12:00. 10:00~10:59 사이에는 모두 같은 주소 (유효 1~2시간)
    exp = (int(now) // ttl + 2) * ttl
    return f"/files/{file_id}?exp={exp}&sig={_sign(file_id, exp)}"


def verify_file_signature(file_id: int, exp: int, sig: str) -> None:
    """만료 시각이 지났거나 서명이 틀리면 403. compare_digest 는 타이밍 공격을 막는 비교."""
    # bytes 로 비교한다. str 끼리 비교하면 sig 에 ASCII 가 아닌 문자가 있을 때 TypeError(500)가 난다
    if exp < time.time() or not hmac.compare_digest(sig.encode(), _sign(file_id, exp).encode()):
        raise AppError(ErrorCode.FORBIDDEN, "사진 링크가 만료되었거나 올바르지 않습니다.")


# ── 업로드 ────────────────────────────────────────────────


def detect_image_mime(data: bytes) -> str | None:
    """클라이언트가 보낸 Content-Type 대신 파일 시그니처로 형식을 판별한다."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in _HEIC_BRANDS:
        return "image/heic"
    return None


def check_image_decodes(data: bytes) -> None:
    """사진을 끝까지 디코딩해 본다. 앞부분만 이미지처럼 생긴 깨진 파일은 여기서 예외가 난다.
    verify()는 JPEG 끝이 잘린 파일을 통과시키므로 load()로 픽셀까지 읽는다.
    픽셀 수가 지나치게 많은 사진(압축 폭탄)은 Pillow 가 DecompressionBombError 를 낸다."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()


def heic_to_jpeg(data: bytes) -> bytes:
    """HEIC(아이폰 기본 형식)를 JPEG 로 바꾼다. 크롬·엣지·파이어폭스는 <img> 로 HEIC 를 못 보여준다.
    EXIF 회전을 반영하고, 위치 정보 등 EXIF 는 버린다."""
    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=90)
        return out.getvalue()


async def create_file(db: AsyncSession, storage: Storage, *, uploader: User, data: bytes) -> File:
    """사진을 저장하고 files 행을 만든다. 제보 등에 연결(report_id 등)은 각 API에서 한다."""
    # 1. 검사: 크기 → 형식 (확장자·Content-Type 은 조작 가능하므로 실제 바이트로 판별)
    if len(data) > settings.MAX_UPLOAD_SIZE:
        limit_mb = settings.MAX_UPLOAD_SIZE // (1024 * 1024)
        raise AppError(ErrorCode.FILE_TOO_LARGE, f"사진은 {limit_mb}MB 이하만 올릴 수 있습니다.")
    mime = detect_image_mime(data)
    if mime is None:
        raise AppError(ErrorCode.UNSUPPORTED_FILE, "JPG, PNG, WEBP, HEIC 사진만 올릴 수 있습니다.")
    if mime == "image/heic":
        # 브라우저에서 바로 보이도록 JPEG 로 저장한다 (CPU 작업이라 스레드에서)
        try:
            data = await anyio.to_thread.run_sync(heic_to_jpeg, data)
        except Exception as e:
            raise AppError(ErrorCode.UNSUPPORTED_FILE, "HEIC 사진을 읽을 수 없습니다.") from e
        mime = "image/jpeg"
    else:
        # 깨진 사진은 지금 거부한다. 그대로 두면 제보를 낸 뒤 AI 생성 단계에서야 실패한다
        try:
            await anyio.to_thread.run_sync(check_image_decodes, data)
        except Exception as e:
            raise AppError(ErrorCode.UNSUPPORTED_FILE, "사진 파일을 열 수 없습니다.") from e

    # 2. 저장소에 저장. 파일명은 원본 이름 대신 무작위 uuid (충돌·경로 조작 방지), 월별 폴더
    key = f"{datetime.now(KST):%Y/%m}/{uuid.uuid4().hex}{ALLOWED_IMAGE_TYPES[mime]}"
    await storage.save(key, data)

    # 3. DB 기록. 저장소와 DB는 한 트랜잭션이 아니므로, DB 가 실패하면 저장한 파일을 지운다
    file = File(uploader_id=uploader.id, path=key, mime=mime, size=len(data))
    db.add(file)
    try:
        await db.commit()
    except Exception:
        await storage.delete(key)  # DB 저장 실패 시 고아 파일 정리
        raise
    return file


# ── 연결 ──────────────────────────────────────────────────


async def get_attachable_files(db: AsyncSession, uploader: User, file_ids: list[int]) -> list[File]:
    """제보·추가 정보·조치에 붙일 사진을 확인한다 (흐름 2단계).

    본인이 올렸고 아직 어디에도 연결되지 않은 사진만 허용한다.
    사진 행을 잠근다(FOR UPDATE): 같은 사진으로 동시에 두 번 제출하면 두 번째 요청은 첫 번째가
    commit 할 때까지 기다렸다가 '이미 연결됨'을 보고 400 이 된다 (두 제보가 같은 사진을 갖지 않게).
    요청 순서를 유지하고 중복 id 는 한 번만 센다.
    연결(report_id 등 채우기)은 호출한 쪽에서 한다.
    """
    ids = list(dict.fromkeys(file_ids))
    rows = await db.scalars(
        select(File).where(File.id.in_(ids)).order_by(File.id).with_for_update()
    )
    found = {f.id: f for f in rows}
    for file_id in ids:
        file = found.get(file_id)
        if (
            file is None
            or file.uploader_id != uploader.id
            or file.report_id is not None
            or file.info_response_id is not None
            or file.action_id is not None
        ):
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                f"사용할 수 없는 사진입니다 (id={file_id}). 사진을 다시 올려 주세요.",
            )
    return [found[i] for i in ids]


def attach_files(
    files: list[File],
    *,
    report_id: int | None = None,
    info_response_id: int | None = None,
    action_id: int | None = None,
) -> None:
    """get_attachable_files 로 확인한 사진을 제보 원본·추가 제출·조치 중 하나에 붙인다.
    종류(kind)와 보낸 순서(sort_order)도 여기서 정한다. commit 은 호출한 쪽에서 한다."""
    targets = [x for x in (report_id, info_response_id, action_id) if x is not None]
    if len(targets) != 1:
        raise ValueError("report_id, info_response_id, action_id 중 하나만 지정한다")
    if report_id is not None:
        kind = FileKind.ORIGINAL
    elif info_response_id is not None:
        kind = FileKind.ADDITIONAL
    else:
        kind = FileKind.ACTION
    for order, file in enumerate(files):
        file.report_id = report_id
        file.info_response_id = info_response_id
        file.action_id = action_id
        file.kind = kind
        file.sort_order = order


# ── 조회 ──────────────────────────────────────────────────


async def get_report_cover_photo(db: AsyncSession, report_id: int) -> File | None:
    """제보 대표 사진: 작업자가 처음 올린 원본 중 첫 장 (제보 상세, AI 보고서 화면)."""
    return await db.scalar(
        select(File)
        .where(File.report_id == report_id, File.kind == FileKind.ORIGINAL)
        .order_by(File.sort_order, File.id)
        .limit(1)
    )


async def get_report_original_photos(db: AsyncSession, report_id: int) -> list[File]:
    """작업자가 제출할 때 올린 원본 사진 전체, 제출 순서대로 (제출 원본). 추가 제출 사진은 제외."""
    rows = await db.scalars(
        select(File)
        .where(File.report_id == report_id, File.kind == FileKind.ORIGINAL)
        .order_by(File.sort_order, File.id)
    )
    return list(rows)


async def get_info_response_photos(db: AsyncSession, info_response_id: int) -> list[File]:
    """추가 제출 사진 전체, 보낸 순서대로 (추가 제출 내용)."""
    rows = await db.scalars(
        select(File)
        .where(File.info_response_id == info_response_id)
        .order_by(File.sort_order, File.id)
    )
    return list(rows)


async def get_info_responses_photos(db: AsyncSession, info_response_ids: list[int]) -> list[File]:
    """여러 추가 제출의 사진, 답변별로 보낸 순서대로 (AI 다시 생성 입력)."""
    if not info_response_ids:
        return []
    rows = await db.scalars(
        select(File)
        .where(File.info_response_id.in_(info_response_ids))
        .order_by(File.info_response_id, File.sort_order, File.id)
    )
    return list(rows)


async def get_signed_file(
    db: AsyncSession, storage: Storage, file_id: int, exp: int, sig: str
) -> tuple[File, bytes]:
    """서명 확인 → DB 행 조회 → 저장소에서 읽기. 서명을 먼저 확인해 불필요한 DB 조회를 막는다."""
    verify_file_signature(file_id, exp, sig)
    file = await db.get(File, file_id)
    if file is None:
        raise AppError(ErrorCode.NOT_FOUND, "파일을 찾을 수 없습니다.")
    data = await storage.read(file.path)
    if data is None:
        raise AppError(ErrorCode.NOT_FOUND, "저장소에서 파일을 찾을 수 없습니다.")
    return file, data


# ── 정리 ──────────────────────────────────────────────────

ORPHAN_CLEANUP_BATCH = 500  # 한 번에 지우는 최대 행 수 (남으면 다음 주기에)


async def delete_orphan_files(db: AsyncSession, storage: Storage, *, now: datetime) -> int:
    """올린 지 ORPHAN_FILE_TTL_HOURS 가 지났는데 어디에도 연결되지 않은 사진을 지운다.
    지운 수를 돌려준다.

    - DB 행을 먼저 지우고 commit 한 뒤 저장소 파일을 지운다. 반대 순서면 commit 이 실패했을 때
      행은 남고 파일만 사라진다. 이 순서에서 실패하면 파일만 남는다 (화면에는 영향 없음).
    - SKIP LOCKED: 지금 제보에 붙이고 있는 사진(get_attachable_files 가 잠근 행)은 건너뛴다.
    """
    cutoff = now - timedelta(hours=settings.ORPHAN_FILE_TTL_HOURS)
    rows = (
        await db.execute(
            select(File.id, File.path)
            .where(
                File.report_id.is_(None),
                File.info_response_id.is_(None),
                File.action_id.is_(None),
                File.created_at < cutoff,
            )
            .order_by(File.id)
            .limit(ORPHAN_CLEANUP_BATCH)
            .with_for_update(skip_locked=True)
        )
    ).all()
    if not rows:
        return 0
    await db.execute(delete(File).where(File.id.in_([r.id for r in rows])))
    await db.commit()
    for row in rows:
        try:
            await storage.delete(row.path)
        except Exception:
            logger.exception("미연결 사진 파일 삭제 실패 (path=%s)", row.path)
    return len(rows)

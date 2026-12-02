from fastapi import APIRouter, Response, UploadFile, status

from app.auth.dependencies import CurrentUser
from app.core.config import settings
from app.db.session import DbSession
from app.files import service
from app.files.schemas import FileResponse
from app.files.storage import StorageDep

router = APIRouter(prefix="/files", tags=["files"])


@router.post("", status_code=status.HTTP_201_CREATED, summary="사진 업로드")
async def upload_file(
    file: UploadFile, user: CurrentUser, db: DbSession, storage: StorageDep
) -> FileResponse:
    """multipart `file` 필드. JPG·PNG·WEBP·HEIC, 최대 10MB.
    받은 `id`를 제보 제출(`file_ids`)·추가 정보·조치 기록에 넘기고, `url`은 미리보기에 쓴다."""
    # 제한보다 1바이트 더 읽어서 초과 여부만 판단 (큰 파일을 끝까지 읽지 않음)
    data = await file.read(settings.MAX_UPLOAD_SIZE + 1)
    created = await service.create_file(db, storage, uploader=user, data=data)
    return FileResponse.from_model(created)


@router.get(
    "/{file_id}",
    summary="사진 보기 (서명 URL)",
    response_class=Response,
    responses={200: {"content": {"image/*": {}}}},
)
async def get_file(
    file_id: int, exp: int, sig: str, db: DbSession, storage: StorageDep
) -> Response:
    """인증 헤더 없이 API 응답의 `url`(`/files/{id}?exp=&sig=`) 그대로 `<img src>`에 쓴다.
    만료됐거나 서명이 틀리면 403 — 화면을 다시 불러오면 새 주소를 받는다."""
    file, data = await service.get_signed_file(db, storage, file_id, exp, sig)
    return Response(
        content=data,
        media_type=file.mime,
        headers={"Cache-Control": f"private, max-age={settings.FILE_URL_TTL_SECONDS}"},
    )

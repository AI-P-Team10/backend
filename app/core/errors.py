"""공통 에러 형식.

모든 에러 응답은 { "error": { "code": "...", "message": "..." } } 형태로 내려간다.
서비스/라우터에서는 HTTPException 대신 AppError 를 던진다.

    raise AppError(ErrorCode.NOT_FOUND, "제보를 찾을 수 없습니다.")
"""

import logging
from enum import StrEnum
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    INVALID_STATE = "INVALID_STATE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNSUPPORTED_FILE = "UNSUPPORTED_FILE"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


DEFAULT_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 400,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.INVALID_STATE: 409,
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_FILE: 415,
    ErrorCode.AI_UNAVAILABLE: 503,
    ErrorCode.INTERNAL_ERROR: 500,
}

_STATUS_TO_CODE: dict[int, ErrorCode] = {v: k for k, v in DEFAULT_STATUS.items()}


class AppError(Exception):
    def __init__(self, code: ErrorCode, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code or DEFAULT_STATUS[code]


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


def _validation_message(exc: RequestValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "요청 값이 올바르지 않습니다."
    first = errors[0]
    loc = ".".join(str(p) for p in first.get("loc", ()) if p not in ("body", "query", "path"))
    msg = first.get("msg", "잘못된 값")
    # 스키마 검증기의 ValueError 에는 pydantic 이 "Value error, " 를 붙인다 → 떼어 낸다
    msg = msg.removeprefix("Value error, ")
    return f"{loc}: {msg}" if loc else msg


async def _app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message)


async def _validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return error_response(400, ErrorCode.VALIDATION_ERROR, _validation_message(exc))


async def _http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _STATUS_TO_CODE.get(exc.status_code, f"HTTP_{exc.status_code}")
    detail = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return error_response(exc.status_code, code, detail)


class UnhandledErrorMiddleware:
    """처리하지 못한 예외를 500 공통 에러 응답으로 바꾸는 미들웨어.

    Exception 핸들러(_unhandled_error_handler)는 Starlette 가장 바깥(ServerErrorMiddleware)에서
    실행돼서 CORS 미들웨어를 거치지 않는다 → 500 응답에 CORS 헤더가 없어 브라우저가 내용을 막는다.
    이 미들웨어는 CORS 보다 안쪽에 등록해서 500 응답도 CORS 헤더를 달고 나가게 한다.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if started:  # 응답을 이미 보내기 시작했으면 바꿀 수 없다
                raise
            logger.exception("Unhandled error: %s %s", scope["method"], scope["path"])
            response = error_response(500, ErrorCode.INTERNAL_ERROR, "서버 오류가 발생했습니다.")
            await response(scope, receive, send)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s %s", request.method, request.url.path)
    return error_response(500, ErrorCode.INTERNAL_ERROR, "서버 오류가 발생했습니다.")


def register_exception_handlers(app: FastAPI) -> None:
    """CORS 미들웨어보다 먼저 호출한다 (먼저 등록한 미들웨어가 안쪽에 놓인다)."""
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)

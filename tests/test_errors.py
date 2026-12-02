import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.core.errors import AppError, ErrorCode, register_exception_handlers

dummy_app = FastAPI()
register_exception_handlers(dummy_app)


class Body(BaseModel):
    location: str


@dummy_app.get("/app-error")
async def raise_app_error():
    raise AppError(ErrorCode.INVALID_STATE, "완료된 제보는 수정할 수 없습니다.")


@dummy_app.post("/validate")
async def validate(body: Body):
    return body


@dummy_app.get("/boom")
async def boom():
    raise RuntimeError("unexpected")


@pytest.fixture
async def test_client():
    transport = ASGITransport(app=dummy_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_app_error_format(test_client):
    res = await test_client.get("/app-error")
    assert res.status_code == 409
    assert res.json() == {
        "error": {"code": "INVALID_STATE", "message": "완료된 제보는 수정할 수 없습니다."}
    }


async def test_validation_error_is_400(test_client):
    res = await test_client.post("/validate", json={})
    assert res.status_code == 400
    body = res.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert "location" in body["message"]


async def test_unhandled_error_is_500(test_client):
    res = await test_client.get("/boom")
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"


async def test_unknown_route_is_404(client):
    res = await client.get("/api/v1/does-not-exist")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "NOT_FOUND"


async def test_unhandled_error_has_cors_headers():
    """500 응답도 CORS 헤더가 있어야 브라우저(프론트)가 에러 본문을 읽을 수 있다.
    실제 앱과 같은 순서로 등록한다: 에러 핸들러(미들웨어) → CORS"""
    cors_app = FastAPI()
    register_exception_handlers(cors_app)
    cors_app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"])

    @cors_app.get("/boom")
    async def cors_boom():
        raise RuntimeError("unexpected")

    transport = ASGITransport(app=cors_app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        res = await c.get("/boom", headers={"Origin": "http://localhost:3000"})

    assert res.status_code == 500
    assert res.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"

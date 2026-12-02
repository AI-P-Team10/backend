from fastapi import APIRouter
from sqlalchemy import text

from app.ai_reports.generator import ollama_status
from app.db.session import DbSession

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/db")
async def health_db(db: DbSession) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok"}


@router.get("/ai")
async def health_ai() -> dict[str, str]:
    """Ollama 접속과 모델 설치 여부. ollama=unreachable 이면 Ollama 앱(또는 컨테이너)을 켠다."""
    return await ollama_status()

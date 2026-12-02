# backend

AI-P Team10 백엔드 (FastAPI + PostgreSQL)

## 기술 스택
- Python 3.11, [uv](https://docs.astral.sh/uv/)
- FastAPI, Pydantic Settings
- SQLAlchemy 2.0 (async, asyncpg), Alembic
- pytest, ruff

## 시작하기

```bash
# 1. uv 설치 (최초 1회)
brew install uv            # 또는 curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. 의존성 설치
uv sync

# 3. 환경변수
cp .env.example .env

# 4. 로컬 DB 실행
docker compose up -d

# 5. 마이그레이션 적용
uv run alembic upgrade head

# 6. 서버 실행
uv run fastapi dev app/main.py
```

- API 문서: http://localhost:8000/docs
- 헬스체크: `GET /api/v1/health`, `GET /api/v1/health/db`

## 프로젝트 구조 (도메인별)

```
app/
  main.py            # FastAPI 앱, 라우터 등록
  core/config.py     # 환경설정 (.env)
  db/
    base.py          # ORM Base
    session.py       # 비동기 세션, DbSession 의존성
  health/router.py   # 헬스체크
  <domain>/          # 예: users/
    router.py        # API 엔드포인트
    schemas.py       # Pydantic 요청/응답 스키마
    service.py       # 비즈니스 로직
    models.py        # SQLAlchemy 모델
alembic/             # DB 마이그레이션
tests/
```

### 새 도메인 추가하기
1. `app/<domain>/` 에 `router.py`, `schemas.py`, `service.py`, `models.py` 작성
2. `app/main.py` 에서 `api_router.include_router(...)` 로 라우터 등록
3. 모델이 있다면 `alembic/env.py` 에 `from app.<domain> import models` 추가 후
   `uv run alembic revision --autogenerate -m "메시지"` → `uv run alembic upgrade head`

## 자주 쓰는 명령어

```bash
uv add <패키지>          # 의존성 추가 (dev는 --dev)
uv run pytest            # 테스트
uv run ruff check --fix . && uv run ruff format .   # 린트/포맷
```

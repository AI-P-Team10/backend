# backend

AI-P Team10 백엔드 (FastAPI + PostgreSQL)

## 기술 스택
- Python 3.11, [uv](https://docs.astral.sh/uv/)
- FastAPI, Pydantic Settings
- SQLAlchemy 2.0 (async, asyncpg), Alembic
- pytest, ruff

## 시작하기

### A. Docker로 전부 실행 (추천, Docker만 있으면 됨)
```bash
make up          # = docker compose up -d --build
```
- API + PostgreSQL 이 뜨고, 시작할 때 마이그레이션이 자동 적용된다.
- 소스가 컨테이너에 마운트돼 있어서 코드를 고치면 자동 reload 된다.
- API 문서: http://localhost:8000/docs
- 로그 `make logs`, 중지 `make down`, 테스트 `make test-docker`

### B. 로컬에서 서버 실행 (DB만 Docker)
```bash
brew install uv          # 최초 1회 (또는 curl -LsSf https://astral.sh/uv/install.sh | sh)
uv sync
cp .env.example .env
make db                  # = docker compose up -d db
uv run alembic upgrade head
uv run fastapi dev app/main.py
```

헬스체크: `GET /api/v1/health`, `GET /api/v1/health/db`

예시 데이터가 필요하면 `make seed` (로컬은 `uv run python -m app.db.seed`). 임시 인증은 `X-User-Id` 헤더: 1=작업자 김현장, 2=관리자 김관리.

> `app_test` DB가 없다는 에러가 나면 예전 DB 볼륨이 남아 있는 것. `docker compose down -v` 후 다시 실행 (로컬 DB 데이터 삭제됨).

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
3. 모델이 있다면 `app/db/models.py` 에 모델 import 추가 후
   `uv run alembic revision --autogenerate -m "메시지"` → `uv run alembic upgrade head`

## 자주 쓰는 명령어

```bash
make up / make down / make logs      # Docker 개발 환경
make test                            # 로컬 테스트 (DB 컨테이너 필요)
make test-docker                     # 컨테이너 안에서 테스트
make revision m="add something"      # 마이그레이션 생성 (Docker 환경)
make lint                            # ruff 린트 + 포맷
make seed                            # 시드 데이터 (기존 데이터 삭제 후 재입력)
uv add <패키지>                       # 의존성 추가 (dev는 --dev) → Docker는 make up 으로 재빌드
```

## 테스트
- 실제 PostgreSQL 테스트 DB(`app_test`)를 쓴다.
- `tests/conftest.py` 픽스처
  - `db`: 테스트마다 트랜잭션을 열고 끝나면 롤백 (데이터 안 남음)
  - `client`: `get_db`를 테스트 세션으로 바꾼 httpx 클라이언트
- PR을 올리면 GitHub Actions(`.github/workflows/ci.yml`)가 ruff와 pytest를 자동으로 실행한다.

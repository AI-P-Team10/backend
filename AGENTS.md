# AGENTS.md

AI-P Team10 백엔드 저장소. 이 문서는 팀원과 AI 코딩 에이전트(Codex, Claude Code 등)가 함께 따르는 규칙이다.
규칙을 바꿀 때는 이 파일만 수정한다. `CLAUDE.md`에는 머리말과 `@AGENTS.md`(이 파일 불러오기)만 두고 규칙을 쓰지 않는다.

## 기술 스택
- Python 3.11, 패키지 관리는 **uv** (`pip install` 사용 금지 → `uv add <pkg>`, dev 의존성은 `uv add --dev <pkg>`)
- FastAPI, pydantic-settings
- PostgreSQL + SQLAlchemy 2.0 **async** (asyncpg) + Alembic
- pytest(+pytest-asyncio, httpx), ruff
- VLM: Ollama (`settings.OLLAMA_HOST`, `settings.OLLAMA_MODEL`, 기본 `qwen3-vl:8b-instruct`)
  - Mac: Docker 안의 Ollama는 GPU(Metal)를 못 쓴다. Ollama 앱을 호스트에서 직접 실행하고 `make up`을 쓴다 (API 컨테이너가 `host.docker.internal:11434`로 접속).
  - Windows/Linux: `make up-ollama`(CPU) 또는 `make up-gpu`(NVIDIA)로 Ollama 컨테이너까지 띄우고, 처음 한 번 `make pull-model`.

## 자주 쓰는 명령어
```bash
make up                                   # Docker로 API + DB 실행 (자동 마이그레이션·reload)
make up-ollama / make up-gpu              # + Ollama 컨테이너 (Windows/Linux, CPU / NVIDIA GPU)
make pull-model                           # Ollama 컨테이너에 모델 받기 (처음 한 번)
make down / make logs                     # 중지 (Ollama 포함) / API 로그
make db                                   # DB만 실행 (로컬 uv 개발 시)
uv sync                                   # 로컬 의존성 설치
uv run fastapi dev app/main.py            # 로컬 개발 서버 (http://localhost:8000/docs)
make test                                 # 테스트 (DB 컨테이너 필요) = uv run pytest
uv run pytest tests/test_reports.py::test_list_paging -q   # 테스트 하나만
uv run pytest -k timeline -q              # 이름에 timeline 이 들어간 테스트만
make test-docker                          # 컨테이너 안에서 테스트
uv run alembic revision --autogenerate -m "..."   # 마이그레이션 생성
make lint                                 # ruff 린트/포맷
make seed                                 # 시드 데이터 다시 넣기 (기존 데이터 삭제)
make psql                                 # 개발 DB 접속 (EXPLAIN ANALYZE 실행)
```

## 작업 흐름: 이슈 → 브랜치 → PR
1. **이슈 생성**: 작업 전에 GitHub 이슈부터 만든다. 템플릿(기능 추가 / 버그 / 리팩터링 / 설정·환경 / 문서 / DB 모델 변경 요청)을 골라 목적과 할 일 체크리스트를 적는다.
   - `gh issue create`(CLI·AI 에이전트)로 만들 때도 템플릿 항목(목적, 할 일)을 본문에 똑같이 채운다.
2. **브랜치 생성**: 최신 `main`에서 `<type>/<이슈번호>-<짧은-설명>` 형식으로 만든다.
   - 예: `feat/12-user-signup`, `fix/15-login-500`, `chore/1-initial-setup`
   - type: `feat` `fix` `refactor` `chore` `docs` `test`
3. **커밋**: Conventional Commits 형식 + 한국어 설명
   - `feat: 회원가입 API 추가`, `fix: 로그인 시 500 에러 수정`
   - 하나의 커밋에는 하나의 논리적 변경만 담는다.
4. **PR**: `main` 대상으로 연다. 제목은 커밋 규칙과 같은 형식이고, 본문은 PR 템플릿(`.github/pull_request_template.md`)을 채운다. `Closes #<이슈번호>` 필수.
   - **`main`에 직접 push하지 않는다.** PR은 squash 머지한다.
   - **실행 결과 첨부**: 리뷰어가 코드를 실행하지 않고도 결과를 볼 수 있게, 본문 「실행 결과」에 아래 캡처를 붙인다. 아래 「PR 실행 결과 캡처」 참고.
5. AI 도구의 Co-Authored-By나 "Generated with ..." 문구는 커밋과 PR에 넣지 않는다.

### PR 실행 결과 캡처
| PR 종류 | 붙일 것 |
|---|---|
| API 추가·변경 | Swagger 실행 화면. 정상 응답 1장 + 중요한 에러(403, 404, 409 등) 응답 |
| AI 보고서 생성·프롬프트 변경 | 위 Swagger 화면 + 실제 같은 제보(예: 고장 난 설비 사진)로 만든 **보고서 예시 화면**과 **프롬프트 전문** (`<details>`로 접기) |
| 버그 수정, 문서, 설정 | 필요 없음. 바뀐 동작을 보여줄 수 있으면 붙인다 |

캡처 방법
1. `make up` → `make seed`로 시드 데이터를 넣고 `http://localhost:8000/docs`를 연다.
2. API를 펼치고 **Try it out** → 헤더 `x-user-id`(1 작업자, 2 관리자, 3 작업자)와 값 입력 → **Execute**.
3. API 제목부터 **Server response**(상태 코드와 응답 본문)까지 한 장에 보이게 캡처한다.
   - 화면 그대로 넣는다. 화살표·박스·글씨를 덧그리거나 응답을 고치지 않는다.
4. PR 본문 편집 화면에 이미지를 끌어다 놓으면 `https://github.com/user-attachments/assets/...` 주소가 들어간다. 각 이미지 위에 무엇을 요청했는지 한 줄 적는다.
   ```markdown
   ## 실행 결과
   **관리자(x-user-id: 2)가 R-001 조회 → 200**
   <img width="900" alt="R-001 조회" src="https://github.com/user-attachments/assets/..." />
   ```
- AI 에이전트는 `gh` CLI로 이미지를 올릴 수 없다. 브라우저 자동화로 GitHub 첨부 주소를 받은 뒤 `gh pr edit --body-file`로 본문을 고친다. Playwright가 만든 `.playwright-mcp/` 폴더는 커밋하지 않고 지운다.

## 프로젝트 구조 (도메인별)
```
app/
  main.py            # FastAPI 앱 생성, 미들웨어, 라우터 등록 (/api/v1)
  core/config.py     # Settings (.env에서 읽음) — 설정값은 반드시 여기서 가져온다
  core/errors.py     # 공통 에러 형식 (AppError, ErrorCode)
  core/schemas.py    # 스키마 베이스(Schema), KSTDatetime, UserRef
  auth/dependencies.py  # get_current_user, CurrentUser, ManagerUser, WorkerUser
  db/
    base.py          # ORM Base, naming convention, str_enum 헬퍼
    models.py        # 전체 모델 등록 (Alembic autogenerate용)
    session.py       # async 엔진/세션, DbSession 의존성
  health/router.py   # 헬스체크
  <domain>/          # 기능 단위 폴더 (예: users/, posts/)
    router.py        # 엔드포인트 (HTTP 처리만)
    schemas.py       # Pydantic 요청/응답 모델
    service.py       # 비즈니스 로직, DB 접근
    queries.py       # (필요할 때) 다른 도메인이 쓰는 읽기 전용 조회. 모델만 import 한다
    models.py        # SQLAlchemy 모델
alembic/             # 마이그레이션 (versions/에 리비전 파일)
tests/               # app 구조를 따라 test_<domain>.py
```

### 요청 처리 흐름
```
요청 → app/main.py (/api/v1 라우터 등록, CORS, 공통 에러 핸들러)
     → router: 인증 의존성(CurrentUser 등, 지금은 X-User-Id 헤더) + 요청 검증(pydantic)
     → service: 권한 검사(get_viewable_report) + 쿼리 + change_status/add_event → commit
     → 응답 스키마(KSTDatetime, UserRef, Page[T])
에러: service 에서 AppError 를 던지면 core/errors.py 가 { "error": { code, message } } 로 바꾼다.
      요청 검증 실패도 400 VALIDATION_ERROR 로 같은 형식이 된다.
```

제보 제출부터 AI 보고서까지
```
POST /files (사진마다)  → files 행 생성, 아직 제보에 연결 안 됨
POST /reports          → 사진 연결 + 제보(ai_status=pending) + SUBMITTED 이벤트 → commit → 201 응답
  └ BackgroundTasks    → ai_reports.service.generate_ai_report (응답 후 실행, 약 30~45초)
       ① 짧은 세션으로 입력 읽기 → ② 세션 없이 VLM 2단계 호출 → ③ 새 세션으로 결과 저장
       성공: ai_reports 새 버전 + 제목 갱신 + AI_REPORT_GENERATED / 실패: ai_error + AI_REPORT_FAILED
```
- 요청 세션은 응답 후 닫히므로 백그라운드 작업은 세션을 새로 연다. 요청 안에서는 `SessionFactory` 의존성으로 받은 `session_factory`를 넘기고 (테스트에서 바꿔 끼울 수 있음), 요청 밖(lifespan 등)에서는 `app.db.session.SessionLocal`을 쓴다.
- VLM 메모리 때문에 한 번에 한 건씩만 생성한다 (`asyncio.Lock`). 서버가 재시작되면 `main.py` lifespan 이 `ai_status=pending`인 제보를 다시 생성한다.

### 예시 API (새 API를 만들 때 이 구조를 따른다)
`GET /api/v1/reports/{id}` (제보 상세)
- `app/reports/router.py`: 경로, 인증(`CurrentUser`), 반환 타입만 둔다. 로직은 `service` 호출 한 줄.
- `app/reports/service.py`: 조회, 권한 검사(`ensure_can_view`), 응답 조립. 없으면 404, 권한이 없으면 403을 `AppError`로 던진다.
- `app/reports/schemas.py`: 명세서 응답 형식 그대로 정의한 스키마
- `tests/test_reports.py`: 시드 데이터로 정상, 404, 403, 401을 테스트한다.
- 제보를 다루는 다른 API는 `service.get_viewable_report(db, code, user)`로 조회와 권한 검사를 재사용한다.

### 새 도메인 추가 절차
1. `app/<domain>/`에 `__init__.py`, `router.py`, `schemas.py`, `service.py`, `models.py`를 만든다.
2. `app/main.py`에서 `api_router.include_router(<domain>_router)`로 등록한다.
3. 모델이 있다면 `app/db/models.py`(모델 등록 모듈)에 import와 `__all__`을 추가한다.
4. `uv run alembic revision --autogenerate -m "<변경 내용>"`으로 리비전을 만든다. 생성된 파일을 **직접 검토**한 뒤 `uv run alembic upgrade head`로 적용한다.
5. `tests/test_<domain>.py`를 추가한다.

## 코드 컨벤션
### 레이어 책임
- `router`: 요청 검증, 의존성 주입, service 호출, 응답 반환만 한다. 비즈니스 로직과 쿼리는 넣지 않는다.
- `service`: 비즈니스 로직과 DB 쿼리를 담당한다. FastAPI 객체(Request 등)에 의존하지 않는다.
- 도메인끼리 참조할 때는 다른 도메인의 `service`를 호출한다. 다른 도메인의 router는 import하지 않는다.
  - 다른 도메인 테이블(예: `AiReport`, `File`, `InfoResponse`)을 직접 `select`하지 않는다. 그 도메인에 조회 함수를 만들어 부른다.
  - 서로 service를 import해서 순환 import가 되면, 읽기 전용 조회는 그 도메인의 `queries.py`(모델만 import)에 둔다. 예: `ai_reports/queries.py`, `info_requests/queries.py`
  - 사진을 제보·추가 제출·조치에 붙일 때는 `app.files.service.attach_files(files, report_id=... | info_response_id=... | action_id=...)`를 쓴다 (`kind`, `sort_order`를 함께 채움).

### FastAPI
- 의존성은 `Annotated` 방식으로 쓴다: `db: DbSession` (ruff B008 때문에 `= Depends(...)` 기본값 방식은 쓰지 않는다)
- 라우터는 `APIRouter(prefix="/<domain>s", tags=["<domain>"])`로 만든다. URL은 복수형 소문자, 단어는 하이픈으로 잇는다.
- 응답에는 `response_model` 또는 반환 타입 힌트를 지정한다. ORM 객체를 그대로 반환하지 말고 스키마로 변환한다.
- 에러는 `HTTPException` 대신 `AppError(ErrorCode.NOT_FOUND, "제보를 찾을 수 없습니다.")`로 던진다 (`app/core/errors.py`).
  - 응답은 항상 `{ "error": { "code", "message" } }` 형식이다. 요청 검증 실패는 400 `VALIDATION_ERROR`로 내려간다.
  - 새 에러 코드가 필요하면 `ErrorCode`와 `DEFAULT_STATUS`에 추가한다.
- 인증은 `app/auth/dependencies.py`의 의존성을 쓴다.
  - `user: CurrentUser` (로그인 사용자), `user: ManagerUser` / `user: WorkerUser` (역할 제한, 아니면 403)
  - [임시] 로그인 완성 전까지 `X-User-Id` 헤더로 사용자를 지정한다. Swagger에서도 헤더 입력칸으로 테스트할 수 있다.
  - `get_current_user`의 이름과 반환 타입은 유지하고, 로그인 구현 시 내부만 JWT로 바꾼다.

### 제보 상태·타임라인 (필수)
- 제보 상태는 **반드시 `change_status(report, ReportStatus.X)`로만** 바꾼다 (`app/reports/status.py`). `report.status = ...` 직접 대입 금지.
  - 순서: unreviewed → reviewing → in_progress → done. 건너뛰기는 되고 되돌리기와 완료 후 변경은 409 `INVALID_STATE`.
  - 확인 시각(`acknowledged_at`)과 완료 시각(`completed_at`)은 이 함수가 기록한다.
- 타임라인은 **반드시 `add_event(db, report_id=..., type=EventType.X, ...)`로만** 남긴다 (`app/timeline/service.py`).
  - `change_status()`는 이벤트를 남기지 않으므로, 상황에 맞는 이벤트(ACKNOWLEDGED, COMPLETED 등)를 직접 기록한다.
  - `title`은 200자, `detail`은 500자를 넘으면 잘라서(끝에 `…`) 저장한다. 긴 글은 ref로 여는 화면에서 보여준다.
- 조치 완료(done)로 바꿀 때는 `app.info_requests.service.close_open_requests(db, report)`도 호출한다. 답변 안 된 추가 정보 요청을 `closed`로 닫고 `awaiting_info`를 false로 바꾼다.
- 세 함수 모두 commit하지 않는다. 호출한 쪽에서 한 번에 commit한다.

### 파일(사진)
- 사진은 먼저 `POST /files`로 올리고, 다른 API는 `file_ids`만 받아 `files.report_id`(또는 `info_response_id`, `action_id`)를 채운다.
  - `file_ids` 검사는 `app.files.service.get_attachable_files(db, user, file_ids)`를 쓴다. 본인이 올렸고 아직 연결 안 된 사진만 통과한다 (아니면 400).
  - 연결은 `attach_files()`로 한다. 24시간(`ORPHAN_FILE_TTL_HOURS`) 안에 연결되지 않은 사진은 서버가 지운다.
- 응답에 사진 주소를 넣을 때는 **반드시 `app.files.service.file_url(file.id)`** 를 쓴다. 만료 시각과 서명이 붙은 주소(`/files/1?exp=&sig=`)가 만들어진다.
  - 프론트는 이 주소를 인증 헤더 없이 `<img src>`에 바로 쓴다. 그래서 **누가 볼 수 있는지는 주소를 내려주는 API에서 검사**해야 한다.
- 저장은 `app/files/storage.py`의 `Storage`(지금은 로컬 `uploads/`)를 쓴다. 파일 경로를 직접 다루지 않는다.

### AI 보고서 양식
- `ai_reports.content`는 `app/ai_reports/schemas.py`의 **`AiReportContent`** 형태다. 저장 전에 반드시 이 스키마로 검증한다 (VLM 결과, 관리자 수정 모두).
- 위험성 수준(`risk.level`)은 가능성 × 중대성으로 **서버가 계산**한다. VLM이나 클라이언트가 보낸 값을 쓰지 않는다.
  - 근거가 부족하면(`photo_matches=false`이거나 사진 근거 관찰이 없음) 서버가 가능성을 한 단계 높인다 (`raise_risk_if_uncertain`, AI 생성에만 적용, 관리자 수정본에는 적용 안 함).
- 보고 개요(위치·설비·일시·제보자)는 보고서 content에 넣지 않고 제보(reports) 값으로 보여준다.
- 프롬프트는 `app/ai_reports/prompt.py`에 있다. 고치면 `PROMPT_VERSION`을 올린다.
- 생성은 제보 제출 뒤 백그라운드에서 2단계로 한다 (`app/ai_reports/service.py`, `generator.py`).
  ① 사진만 보고 묘사(`photo_summary`) → ② 묘사 + 제보 정보로 보고서. 한 번에 보내면 설명 내용을 사진에서 본 것처럼 쓴다.
  - `photo_matches=false`면 사진과 설명이 다르다는 뜻이다. 화면에서 경고하고 재촬영을 안내한다.
  - 한 번에 한 건씩 생성하고, 서버가 재시작되면 `ai_status=pending`인 제보를 다시 생성한다.
- 테스트는 실제 VLM을 부르지 않는다. `tests/conftest.py`의 `FakeGenerator`(`generator` 픽스처)가 대신한다. `generator.error = "..."`로 실패를 흉내낸다.
- Ollama 상태 확인: `GET /api/v1/health/ai`

### 시드 데이터
- `app/db/seed.py`: Figma 예시 기준. 실행하면 전체 데이터를 지우고 다시 넣는다.
- 임시 인증용 사용자 ID: `1`=김현장(worker), `2`=김관리(manager), `3`=이작업(worker)
- 제보 R-001(검토 중, AI v2, 추가 정보 답변), R-002(검토 중), R-003(미확인), R-004(완료, 조치 기록)
- 사진은 `app/db/seed_photos/`(Pexels 무료 사진, 출처는 그 폴더 README)에 있고, `make seed`가 저장소 `uploads/seed/`에 복사한다. 테스트에서 사진 파일까지 필요하면 `seed(db, storage)`로 부른다.
- 테이블이나 예시 데이터가 바뀌면 시드도 같이 고친다.

### 담당 영역
- 도메인 폴더 단위로 담당한다. 자기 담당 폴더만 수정하고, 다른 영역이 필요하면 담당자에게 요청한다.
  - 한하람: `reports`, `ai_reports`, `info_requests`, `files`, 공통(`core`, `db`, `timeline`)
  - 백엔드 팀원: `auth`, `users`, `master`(위치·설비), `dashboard`, `actions`
- **DB 모델(`models.py`)과 마이그레이션은 한하람만 수정한다.** 필드가 필요하면 「DB 모델 변경 요청」 이슈로 요청한다.
- `app/main.py` 라우터 등록은 각자 자기 라우터 한 줄만 추가한다.

### 스키마 (Pydantic v2)
- 이름은 `<Model>Create`, `<Model>Update`, `<Model>Response` 형식으로 짓는다.
- 스키마는 `app.core.schemas.Schema`를 상속한다. `from_attributes=True`가 켜져 있어서 ORM 객체에서 바로 변환된다.
- 응답의 시간 필드는 `KSTDatetime`을 쓴다. `2026-11-30T10:20:00+09:00` 형식으로 나간다.
- 사용자 요약 `{ id, name }`은 `UserRef`를 쓴다.
- 응답 필드 이름과 형태는 노션 API 명세서를 따른다. 제보 `id`는 DB id가 아니라 코드(`R-001`)다.

### DB / SQLAlchemy 2.0
- 전부 async로 작성한다: `AsyncSession`, `await db.execute(select(...))`
- 모델은 `Mapped[...]`와 `mapped_column(...)` 타입 선언 방식을 쓴다. 테이블명은 복수형 snake_case로 짓는다.
- Enum은 `StrEnum` + `str_enum(...)` 헬퍼를 쓴다 (DB에는 VARCHAR + CHECK로 저장).
- 시간 컬럼은 `DateTime(timezone=True)`를 쓴다.
- 스키마 변경은 반드시 Alembic 마이그레이션으로 한다. 이미 머지된 마이그레이션 파일은 수정하지 않고 새 리비전을 추가한다.

### 테스트
- 새 API에는 `tests/test_<domain>.py` 테스트를 함께 작성한다.
- 테스트는 단위 테스트가 아니라 **API 통합 테스트**가 기본이다. `client` 픽스처로 실제 앱(라우터 → 서비스 → DB)을 호출한다.
  - 계산만 하는 순수 함수(예: `risk_level`, `file_url`)는 함수를 직접 부르는 단위 테스트로 쓴다.
- 의존성 처리 (`tests/conftest.py`)

  | 의존성 | 테스트에서 | 이유 |
  |---|---|---|
  | DB | **실제 PostgreSQL 컨테이너**의 `app_test` DB. 테스트마다 트랜잭션을 열고 끝나면 롤백 | 쿼리·제약조건·시간대가 운영과 같아야 함. **SQLite로 대체하지 않는다** |
  | VLM(Ollama) | `FakeGenerator`로 교체 (`generator` 픽스처, `generator.error = "..."`로 실패 흉내) | 느리고(약 40초) 결과가 매번 다름 |
  | 사진 저장소 | 테스트마다 임시 폴더(`tmp_path`)의 `LocalStorage` | 실제 `uploads/`를 건드리지 않음 |
  | 백그라운드 세션 | 테스트 `db` 세션을 그대로 넘김 | 롤백 범위 안에서 결과를 확인 |

- 실행: `make db`로 DB 컨테이너를 띄운 뒤 `make test`. 로컬에 uv가 없으면 `make test-docker`.
- `db` 픽스처로 데이터를 준비한다 (보통 `seed(db)`). 테스트마다 롤백되므로 정리 코드는 필요 없다.

### 쿼리 실행 계획 (EXPLAIN ANALYZE)
- **새 쿼리를 추가하거나 바꾼 PR에는 `EXPLAIN ANALYZE` 결과를 PR 본문 「쿼리 실행 계획」에 붙인다** (복사해 붙이거나 캡처).
  - 대상: 목록·검색·집계처럼 조건, 조인, 정렬이 있는 쿼리. `db.get(Model, id)` 같은 기본 키 조회는 생략해도 된다.
- 방법
  1. `.env`에 `SQL_ECHO=true`를 넣고 서버를 다시 띄운 뒤 API를 호출하면, 실행된 SQL과 파라미터가 로그(`make logs`)에 찍힌다.
  2. `make psql`로 개발 DB에 접속해 파라미터(`$1` 등)를 실제 값으로 바꿔 실행한다.
     ```sql
     EXPLAIN (ANALYZE, BUFFERS) SELECT ... ;
     ```
  3. 결과 전체와 한 줄 해석(어떤 인덱스를 쓰는지, Seq Scan이면 왜 괜찮은지)을 PR에 적는다.
- 시드 데이터는 몇 건뿐이라 PostgreSQL이 인덱스 대신 Seq Scan을 고르는 게 정상이다. 인덱스를 탈 수 있는지 보려면 같은 세션에서 `SET enable_seqscan = off;` 후 다시 실행한 결과도 붙인다.
- 실행 계획에서 큰 테이블 Seq Scan, 정렬용 인덱스 없음 등이 보이면 인덱스가 필요한지 PR에 적고, 모델 변경은 「DB 모델 변경 요청」 이슈로 요청한다.

### 일반
- 함수 시그니처에는 타입 힌트를 필수로 단다. 라인 길이는 100이다 (ruff 설정 따름).
- 네이밍: 함수와 변수는 snake_case, 클래스는 PascalCase, 상수는 UPPER_SNAKE_CASE
- 설정값과 비밀값은 코드에 하드코딩하지 않는다. `app/core/config.py`의 `settings`를 쓰고, 새 환경변수를 추가하면 `.env.example`에도 추가한다.
- `.env`는 커밋하지 않는다.

### 주의사항 (실제로 겪은 문제)
- `app/main.py`의 `import app.db.models`를 지우지 않는다. 모델이 다 등록되지 않으면 FK 대상 테이블을 못 찾아 요청이 500이 된다 (`tests/test_app_import.py`가 확인).
- Python 3.11이라 PEP 695 제네릭 문법(`def f[T]()`, `class Page[T]`)을 쓸 수 없다. `TypeVar`, `Generic[T]`를 쓴다.
- ruff는 한글을 두 칸으로 세서 줄 길이(E501)에 자주 걸린다. 줄을 나누고, 줄바꿈하면 안 되는 프롬프트·시드 파일만 파일 맨 위에 `# ruff: noqa: E501`을 둔다.
- `FastAPI(debug=True)`를 켜지 않는다 (`settings.DEBUG`도 넘기지 않는다). 500 에러가 HTML 트레이스백으로 나가서 공통 에러 형식이 깨진다. 트레이스백은 로그로 본다.
- API 컨테이너 안에서 `localhost`는 컨테이너 자신이다. 그래서 `docker-compose.yml`의 `environment:`가 컨테이너용 주소를 정하고, `.env`의 같은 값을 덮어쓴다.
  - DB: `DATABASE_URL`은 compose에 `db:5432`로 고정돼 있다. `.env`를 고쳐도 컨테이너에는 반영되지 않는다.
  - Ollama: `.env`의 `OLLAMA_HOST`가 아니라 `DOCKER_OLLAMA_HOST`로 바꾼다. 기본은 호스트의 Ollama(`host.docker.internal:11434`)이고, `make up-ollama`/`make up-gpu`가 `ollama:11434`로 바꾼다.
  - `.env`의 `localhost` 주소는 `uv run`으로 로컬에서 서버를 띄울 때만 쓰인다.

## 커밋/PR 전 체크리스트
- [ ] `uv run ruff check . && uv run ruff format --check .` 통과
- [ ] `uv run pytest` 통과
- [ ] 쿼리를 추가·변경했으면 `EXPLAIN ANALYZE` 결과를 PR 본문에 첨부
- [ ] API·AI 결과물이 있으면 Swagger 실행 화면(편집 없이)과 산출물을 PR 본문 「실행 결과」에 첨부
- [ ] 의존성을 바꿨으면 `pyproject.toml`과 `uv.lock`을 함께 커밋
- [ ] 모델을 바꿨으면 마이그레이션 파일 포함
- [ ] 새 환경변수가 있으면 `.env.example` 반영

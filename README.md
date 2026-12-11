# AI-P Team10 백엔드

제조 현장 작업자가 사진과 함께 이상 상황을 제보하면, AI(VLM)가 「현장 유해·위험요인 보고서」 초안을 만들고, 관리자가 검토하고 조치해서 완료까지 처리하는 서비스의 백엔드입니다.

```
제보 상태: 미확인(unreviewed) → 검토 중(reviewing) → 처리 중(in_progress) → 완료(done)
```

- 화면 설계: [Figma](https://www.figma.com/design/7wEyKVPmdXRzBag7X8XOmq/P%EC%8B%A4%EB%AC%B4-10%EC%A1%B0?node-id=0-1)
- 개발 규칙, 폴더 구조, 코드 컨벤션: [AGENTS.md](AGENTS.md)

## 주요 기능

| 기능 | 설명 | 상태 |
|---|---|---|
| 사진 업로드 | JPEG·PNG·WebP·HEIC (HEIC는 JPEG로 변환), 만료 시간이 있는 서명 URL로 조회 | ✅ |
| 제보 | 제출, 목록(검색·상태·기간 필터, 페이지), 상세, 제출 원본, 진행 타임라인 | ✅ |
| AI 보고서 생성 | 제보 제출 후 백그라운드에서 Ollama VLM으로 초안 생성 | ✅ |
| AI 보고서 조회·수정 | 버전 목록·조회, 관리자 수정(새 버전), 다시 생성 | ✅ |
| 제보 확인 | 관리자가 확인하면 검토 중으로 바뀜 | ✅ |
| 추가 정보 요청 | 관리자 요청 → 작업자 답변 (사진·설명), 다시 생성할 때 AI 입력에 포함 | ✅ |
| 로그인·로그아웃 | 이메일·비밀번호 로그인, JWT Bearer 인증, Refresh Token 회전·재사용 감지, 로그아웃 시 토큰 폐기 | ✅ |
| 위치·설비 | 로그인 사용자의 사업장 기준 조회 | ✅ |
| 내 정보 | 프로필 조회, 연락처·알림 설정 수정, 작업자 홈 요약 | ✅ |
| 관리자 대시보드 | 상태별 건수, 최근 제보, 확인이 필요한 건수, 일별 접수 현황 | ✅ |
| 현장 조치·완료 보고서 | 조치 기록 임시 저장(처리 중)·완료 저장(완료), 완료 보고서 조회 | ✅ |

## 기술 스택

- Python 3.11, [uv](https://docs.astral.sh/uv/)
- FastAPI, Pydantic v2
- PostgreSQL 16, SQLAlchemy 2.0 (async, asyncpg), Alembic
- Ollama + `qwen3-vl:8b-instruct` (사진을 읽는 VLM)
- Docker Compose, pytest, ruff

## 구성

```
 프론트 ──HTTP──▶ FastAPI (/api/v1) ──▶ PostgreSQL
                     │
                     ├──▶ 사진 저장소 (uploads/)
                     └──▶ Ollama (VLM)   ← 백그라운드 작업에서만 호출
```

제보를 제출하면 응답(201)을 먼저 보내고, AI 보고서는 백그라운드에서 만듭니다 (약 30~45초).

```
POST /files (사진마다)  →  POST /reports (사진 연결, ai_status=pending)  →  201 응답
                                    └ 백그라운드: ① 사진만 보고 묘사  →  ② 묘사 + 제보 내용으로 보고서 초안
                                       성공: ai_reports 새 버전, 제보 제목 갱신 / 실패: ai_error 기록
```

## 빠른 시작

Docker가 필요합니다. 처음 한 번 `cp .env.example .env`를 실행하세요. Windows PowerShell에서는 `Copy-Item .env.example .env`를 사용합니다.

로그인 테스트 전 `python -c "import secrets; print(secrets.token_hex(32))"`로 키를 생성하고 로컬 `.env`의 `JWT_SECRET`에 넣으세요. `FILE_URL_SECRET`과 다른 값을 사용하고 `.env`는 커밋하지 않습니다. 기존 API 컨테이너에 설정을 반영하려면 `docker compose up -d --build api`를 실행합니다.

### Mac

Docker 안의 Ollama는 Mac GPU를 쓰지 못해 매우 느립니다. Ollama 앱을 Mac에서 직접 실행합니다.

```bash
brew install ollama            # 또는 https://ollama.com 에서 앱 설치
ollama serve                   # 앱을 켜 두었으면 생략
ollama pull qwen3-vl:8b-instruct
make up                        # API + DB 실행 (마이그레이션 자동 적용, 코드 수정 시 자동 reload)
make seed                      # 예시 데이터 넣기
```

### Windows / Linux

```bash
make up-ollama                 # API + DB + Ollama(CPU). NVIDIA GPU가 있으면 make up-gpu
make pull-model                # 처음 한 번 모델 받기
make seed
```

### 확인

- API 문서 (Swagger): http://localhost:8000/docs
- AI 연결 상태: http://localhost:8000/api/v1/health/ai (`"ollama": "ok"`, `"model_installed": "true"`이면 준비 완료)

새 개발 DB에 시드를 넣으면 아래 계정을 사용할 수 있습니다. 공통 비밀번호는 공개 개발용 값인 `team10-dev-only`입니다. `make seed`는 개발 DB의 기존 데이터를 초기화하므로 보존할 데이터가 있다면 실행하지 마세요. 기존 시드 계정에 이전 해시가 남아 있으면 계정 해시만 별도로 갱신해야 합니다.

| ID | 이메일 | 사용자 | 역할 |
|---|---|---|---|
| 1 | `worker@a-site.kr` | 김현장 | 작업자 |
| 2 | `manager@a-site.kr` | 김관리 | 관리자 |
| 3 | `worker2@a-site.kr` | 이작업 | 작업자 |

Swagger에서 `POST /api/v1/auth/login`에 이메일과 비밀번호를 보내고 응답의 `token`을 복사합니다. **Authorize**에 토큰을 입력하면 보호 API에 `Authorization: Bearer <token>`이 붙습니다.

토큰은 두 가지입니다.

| 토큰 | 기본 유효기간 | 설정 | 저장 |
|---|---|---|---|
| Access Token (`token`) | 5분 | `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | 서버에 저장하지 않음 (JWT) |
| Refresh Token (`refresh_token`) | 14일 | `JWT_REFRESH_TOKEN_EXPIRE_DAYS` | `refresh_tokens` 테이블에 SHA-256 해시만 저장 |

- **재발급(회전):** API가 401을 주면 `POST /api/v1/auth/refresh`에 `{"refresh_token": "..."}`을 보내 새 `token`과 `refresh_token`을 받습니다. 보낸 Refresh Token은 다시 쓸 수 없으니 새 값으로 바꿔 보관합니다. 새 Refresh Token은 받은 때부터 14일 유효합니다.
- **재사용 감지:** 이미 쓴 Refresh Token이 다시 오면 탈취로 보고, 같은 로그인(family)에서 나온 토큰을 모두 폐기합니다. 그 로그인은 다음 refresh에서 401을 받으므로 다시 로그인해야 합니다. 다른 기기의 로그인은 영향이 없습니다.
- **로그아웃:** `POST /api/v1/auth/logout`은 이 로그인의 Refresh Token을 폐기하고 `200 {}`를 반환합니다. Access Token은 서버에 저장하지 않으므로 만료(최대 5분)까지는 유효합니다.
- refresh가 401이면 로그인 화면으로 보냅니다. 같은 Refresh Token으로 refresh를 동시에 두 번 보내면 두 번째가 재사용으로 처리되니, 클라이언트는 refresh를 한 번만 보내고 나머지 요청은 그 결과를 기다리게 합니다.

유효기간 설정을 바꾸면 변경된 이미지로 `docker compose up -d --build api`를 실행합니다. 새로 발급한 토큰부터 적용됩니다. `.env`에 예전 값(`JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60`)이 남아 있으면 그 값이 기본값보다 우선합니다.

시드 제보: R-001(검토 중, AI 보고서 v2, 추가 정보 답변), R-002(검토 중), R-003(미확인), R-004(완료, 조치 기록)

### 로컬에서 서버 실행 (DB만 Docker)

```bash
uv sync
make db
uv run alembic upgrade head
uv run fastapi dev app/main.py
```

## API

모든 경로 앞에 `/api/v1`이 붙습니다. 요청·응답 상세는 Swagger와 노션 API 명세서를 보세요.

| 메서드 | 경로 | 설명 |
|---|---|---|
| POST | `/auth/login` | 이메일·비밀번호로 로그인하고 `token`, `refresh_token`, `user` 반환 |
| POST | `/auth/refresh` | Refresh Token으로 `token`, `refresh_token` 재발급 (회전, 재사용 감지) |
| POST | `/auth/logout` | Bearer 인증 후 이 로그인의 Refresh Token 폐기, `200 {}` 반환 |
| GET | `/locations`, `/equipment?location_id={id}` | 로그인 사용자의 사업장 위치·설비 조회 |
| GET | `/me` | 내 정보 조회 |
| PATCH | `/me` | 내 정보 수정 (연락처, 알림 설정) |
| GET | `/me/summary` | 작업자 홈 요약 (작업자, 상태별 건수, 최근 제보) |
| GET | `/dashboard/summary` | 관리자 대시보드 요약 (관리자, 상태별 건수, 최근 제보, 확인이 필요한 건수) |
| GET | `/dashboard/daily?days=7` | 관리자 대시보드 일별 접수 현황 (관리자, `days` 1~31) |
| POST | `/files` | 사진 업로드 (multipart) |
| GET | `/files/{id}?exp=&sig=` | 사진 보기 (서명 URL, 인증 헤더 없이 `<img src>`에 사용) |
| POST | `/reports` | 제보 제출 (작업자) |
| GET | `/reports` | 제보 목록 (`status`, `q`, `from`, `to`, `page`, `size`) |
| GET | `/reports/{id}` | 제보 상세 (`id`는 `R-001` 형식 코드) |
| GET | `/reports/{id}/submission` | 작업자 제출 원본 (위치·설비·설명, 원본 사진 전체) |
| GET | `/reports/{id}/timeline` | 진행 타임라인 |
| POST | `/reports/{id}/acknowledge` | 관리자 제보 확인 (미확인 → 검토 중, 이미 확인됐으면 그대로) |
| GET | `/reports/{id}/ai-reports` | AI 보고서 버전 목록 (관리자, 오래된 순) |
| GET | `/reports/{id}/ai-reports/{version}` | AI 보고서 특정 버전 본문 (제보 상세와 같은 권한) |
| POST | `/reports/{id}/ai-reports/{version}/revisions` | AI 보고서 수정 저장, 새 버전 생성 (관리자) |
| POST | `/reports/{id}/ai-reports/regenerate` | AI 보고서 다시 생성, 202 후 백그라운드 생성 (관리자) |
| POST | `/reports/{id}/info-requests` | 추가 정보 요청 보내기 (관리자, 받는 사람은 제보자) |
| GET | `/info-requests/{id}` | 추가 정보 요청 보기 |
| POST | `/info-requests/{id}/responses` | 추가 정보 보내기 (요청받은 작업자, 사진 0~5장 + 설명) |
| GET | `/info-responses/{id}` | 추가 제출 내용 (추가 사진 포함) |
| PUT | `/reports/{id}/action` | 현장 조치 기록 저장 (관리자, `is_draft: true`면 처리 중, `false`면 완료로 바꾸고 열린 추가 정보 요청을 닫음) |
| GET | `/reports/{id}/final-report` | 완료 보고서 (관리자, 완료된 제보만) |
| GET | `/health`, `/health/db`, `/health/ai` | 상태 확인 |

공통 형식

- 에러: `{ "error": { "code": "NOT_FOUND", "message": "제보를 찾을 수 없습니다." } }`. 요청 검증 실패는 400 `VALIDATION_ERROR`입니다.
- 목록: `{ "items": [...], "page": 1, "size": 10, "total": 42 }`
- 시간: 한국 시간(KST)으로 내려갑니다. 예) `2026-11-30T10:20:00+09:00`
- 사용자: `{ "id": 1, "name": "김현장" }`

## AI 보고서

보고서 양식(`app/ai_reports/schemas.py`)은 아래 기준을 따릅니다.

- 산업안전보건법 제36조, 고용노동부 고시 「사업장 위험성평가에 관한 지침」: 유해·위험요인 파악 → 위험성 결정 → 감소대책 순서
- KOSHA GUIDE 「4M 리스크 평가 기법」: 위험요인을 설비·작업환경·사람·관리로 분류하고, 위험성은 가능성 × 중대성으로 판단
- 산업재해 발생 형태 분류: 예상 사고 유형

보고서 항목: 사진 확인, 제보 요약, 관찰 내용, 유해·위험요인(4M), 위험성 판단, 즉시 조치 권고, 현장 확인 사항, 판단 한계

생성 방식

- **2단계로 호출합니다.** 사진과 작업자 설명을 한 번에 보내면, 8B 모델이 설명에만 있는 내용을 사진에서 본 것처럼 썼습니다. 그래서 ① 사진만 보고 묘사한 뒤 ② 그 묘사와 제보 내용으로 보고서를 씁니다. 사진과 설명이 다르면 `photo_matches=false`로 표시합니다.
- 각 단계의 응답은 JSON 스키마로 형태를 강제하고, 저장하기 전에 다시 검증합니다.
- 위험성 수준(`risk.level`)은 AI가 정하지 않습니다. 가능성 × 중대성으로 서버가 계산합니다.
- AI 보고서는 초안입니다. 관리자가 검토하고 수정해서 확정합니다.
- 모델은 M4 16GB Mac에서 돌아가는 크기로 골랐습니다 (`qwen3-vl:8b-instruct`). 다른 모델은 `.env`의 `OLLAMA_MODEL`로 바꿉니다.
- 모델이 같은 말을 끝없이 반복하는 경우가 있습니다(반복 루프). 응답을 스트리밍으로 받으면서 끝부분이 같은 구절의 연속 반복이면 바로 끊고, 그래도 길어지면 출력 길이 상한(`AI_NUM_PREDICT`, 사진 묘사는 사진 수에 맞춰 더 짧게)에서 끊습니다. 반복 억제(`AI_PRESENCE_PENALTY`)도 둡니다. 끊긴 사진 묘사는 끊기기 전까지 살려 쓰고, 제목·목록이 길이 제한을 넘으면 잘라 씁니다. 그래도 형식이 틀리면 temperature를 올려 한 번 더 시도합니다.
- 생성 실패는 로그에 단계·필드·`done_reason`·응답 앞뒤 일부와 함께 남습니다. 로그 시각은 KST입니다.

## 테스트

```bash
make db        # DB 컨테이너 실행
make test      # = uv run pytest
make lint      # ruff
```

- API 통합 테스트입니다. 실제 앱을 호출하고, DB는 실제 PostgreSQL(`app_test`)을 씁니다. 테스트마다 롤백합니다.
- VLM은 가짜 생성기(`FakeGenerator`)로 바꿔서 실제 모델을 부르지 않습니다.
- 보호 API 테스트는 운영 토큰 발급 함수와 테스트용 서명 키를 사용합니다. Docker에서 인증·시드 로그인만 확인하려면 `docker compose run --rm api pytest -q tests/test_auth.py tests/test_seed.py`를 실행합니다.
- 그 밖의 명령어(`Makefile`)와 테스트 작성 규칙은 [AGENTS.md](AGENTS.md)를 보세요.

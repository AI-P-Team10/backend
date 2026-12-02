.PHONY: up up-ollama up-gpu pull-model down logs db test test-docker migrate revision lint shell psql seed

OLLAMA_MODEL ?= qwen3-vl:8b-instruct
OLLAMA_IN_DOCKER = DOCKER_OLLAMA_HOST=http://ollama:11434

up:            ## API + DB 개발 환경 실행 (http://localhost:8000/docs). Ollama는 호스트에서 직접 실행 (Mac)
	docker compose up -d --build

up-ollama:     ## API + DB + Ollama(CPU) 실행 (Windows/Linux)
	$(OLLAMA_IN_DOCKER) docker compose --profile ollama up -d --build

up-gpu:        ## API + DB + Ollama(NVIDIA GPU) 실행 (Windows/Linux)
	$(OLLAMA_IN_DOCKER) docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile ollama up -d --build

pull-model:    ## Ollama 컨테이너에 모델 받기 (처음 한 번): make pull-model OLLAMA_MODEL=qwen3-vl:8b-instruct
	docker compose --profile ollama exec ollama ollama pull $(OLLAMA_MODEL)

down:          ## 컨테이너 중지 (Ollama 포함)
	docker compose --profile ollama down

logs:          ## API 로그 보기
	docker compose logs -f api

db:            ## DB만 실행 (로컬에서 uv 로 서버 돌릴 때)
	docker compose up -d db

test:          ## 로컬에서 테스트 (DB 컨테이너 필요)
	uv run pytest

test-docker:   ## 컨테이너 안에서 테스트
	docker compose run --rm api pytest

migrate:       ## 마이그레이션 적용
	docker compose exec api alembic upgrade head

revision:      ## 마이그레이션 생성: make revision m="add something"
	docker compose exec api alembic revision --autogenerate -m "$(m)"

lint:          ## 린트 + 포맷
	uv run ruff check --fix . && uv run ruff format .

shell:         ## API 컨테이너 셸
	docker compose exec api sh

psql:          ## 개발 DB 접속 (EXPLAIN ANALYZE 실행용)
	docker compose exec db psql -U postgres -d app

seed:          ## 시드 데이터 다시 넣기 (기존 데이터 삭제!)
	docker compose exec api python -m app.db.seed

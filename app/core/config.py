from functools import lru_cache

from pydantic import PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_FILE_URL_SECRET = "dev-only-file-url-secret"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_NAME: str = "AI-P Team10 Backend"
    ENV: str = "local"
    # FastAPI(debug=...)에 넘기지 않는다 (500 에러가 HTML 로 나감). 지금은 쓰는 곳 없음
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/app"
    TEST_DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/app_test"
    # true 면 실행되는 SQL 을 로그로 출력한다 (EXPLAIN ANALYZE 할 쿼리 확인용). 평소에는 false
    SQL_ECHO: bool = False

    # 업로드 파일 저장 위치 (로컬 저장소 기준, 프로젝트 루트 기준 상대 경로 가능)
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB
    # 사진 서명 URL. 배포 환경에서는 반드시 긴 무작위 값으로 바꾼다.
    FILE_URL_SECRET: str = DEV_FILE_URL_SECRET
    FILE_URL_TTL_SECONDS: int = 3600  # 서명 URL 유효 시간 (실제로는 1~2배 사이)
    # 올렸지만 제보·추가 제출·조치에 연결되지 않은 사진은 이 시간이 지나면 지운다 (제출 취소 등)
    ORPHAN_FILE_TTL_HOURS: int = 24
    ORPHAN_FILE_CLEANUP_INTERVAL_SECONDS: int = (
        3600  # 정리 주기. 서버 시작 때 한 번 하고 이 간격으로
    )

    # JWT 발급과 검증에 사용하는 별도의 서명 키
    JWT_SECRET: SecretStr | None = None
    # Access Token 은 짧게, 만료되면 Refresh Token 으로 새로 받는다 (POST /auth/refresh)
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: PositiveInt = 5
    # Refresh Token 유효기간. 회전할 때마다 새 토큰이 이 기간으로 다시 발급된다
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: PositiveInt = 14

    # VLM (Ollama). Docker로 API를 띄우면 docker-compose.yml의 값이 이 값을 덮어쓴다.
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3-vl:8b-instruct"  # thinking 없는 버전 (JSON 출력 안정·빠름)
    # VLM 호출 1번(사진 묘사 또는 보고서 작성)의 제한 시간. M4 16GB 8b 기준 한 번에 약 20초
    OLLAMA_TIMEOUT_SECONDS: int = 120
    # 응답 형식(JSON)이 어긋났을 때 다시 시도하는 횟수. 시간 초과·접속 실패는 다시 시도하지 않는다
    AI_FORMAT_RETRIES: int = 1
    # 제보 1건 생성 전체 제한 시간. 0 이면 OLLAMA_TIMEOUT_SECONDS × 2 (두 단계를 한 번씩).
    # 한 번에 한 건씩 생성하므로, 한 건이 오래 걸리면 뒤의 제보가 모두 기다린다
    AI_TOTAL_TIMEOUT_SECONDS: int = 0
    AI_IMAGE_MAX_SIDE: int = 1024  # VLM 에 보내는 사진 긴 변 (원본은 그대로 보관)
    # VLM 컨텍스트 길이(토큰). 사진 1장이 수백~1천 토큰이라 Ollama 기본값(4096)이면
    # 사진이 여러 장일 때 입력이 잘린다. 0 이면 Ollama 기본값을 쓴다
    AI_NUM_CTX: int = 8192
    # VLM 호출 1번의 출력 상한(토큰). 작은 모델이 같은 말을 반복하며 끝내지 못할 때 끊는 용도.
    # 끊긴 사진 묘사는 살려 쓰고, 끊긴 보고서는 형식 오류로 다시 시도한다. 0 이면 제한 없음.
    # 정상 보고서는 400~1100토큰 정도. 반복 루프는 스트리밍 중에 따로 감지해 더 일찍 끊는다
    AI_NUM_PREDICT: int = 1400
    # 같은 말 되풀이 억제 (Qwen3-VL instruct 권장값 1.5). 작은 모델은 낮은 temperature 에서
    # 같은 구절을 끝없이 반복하기 쉽다. 0 이면 쓰지 않는다
    AI_PRESENCE_PENALTY: float = 1.5

    @property
    def ai_total_timeout(self) -> int:
        return self.AI_TOTAL_TIMEOUT_SECONDS or self.OLLAMA_TIMEOUT_SECONDS * 2

    @model_validator(mode="after")
    def _check_secrets(self) -> "Settings":
        """local 이 아닌 환경(배포)에서 개발용 비밀키로 시작하지 않는다.
        기본값은 코드에 공개돼 있어서, 그대로 쓰면 누구나 사진 서명 URL 을 만들 수 있다."""
        if self.ENV != "local" and (
            self.FILE_URL_SECRET == DEV_FILE_URL_SECRET or len(self.FILE_URL_SECRET) < 32
        ):
            raise ValueError(
                "FILE_URL_SECRET 을 32자 이상 무작위 값으로 설정하세요 "
                "(예: python -c 'import secrets; print(secrets.token_hex(32))')"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

from functools import lru_cache

from pydantic import SecretStr, model_validator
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

    # JWT 발급과 검증에 사용하는 별도의 서명 키
    JWT_SECRET: SecretStr | None = None

    # VLM (Ollama). Docker로 API를 띄우면 docker-compose.yml의 값이 이 값을 덮어쓴다.
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3-vl:8b-instruct"  # thinking 없는 버전 (JSON 출력 안정·빠름)
    OLLAMA_TIMEOUT_SECONDS: int = 180  # 보고서 1건 생성 제한 시간 (M4 16GB 기준 약 45초)
    AI_IMAGE_MAX_SIDE: int = 1024  # VLM 에 보내는 사진 긴 변 (원본은 그대로 보관)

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

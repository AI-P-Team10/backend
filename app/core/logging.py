"""로그 형식: 모든 줄 앞에 KST 시각을 붙인다.

서버 로그(docker logs)로 제보 시각·AI 생성 시간을 맞춰 보려면 시각이 필요하다.

uvicorn 로그(시작 줄·요청 접근 로그)는 실행 방법에 따라 설정되는 시점이 다르다.
- `uvicorn app.main:app`: uvicorn 이 로그를 먼저 설정하고 앱을 불러온다
  → 이미 있는 핸들러의 형식을 바꾼다.
- `fastapi run`/`fastapi dev`: 앱을 먼저 불러온 뒤 uvicorn 이 기본 설정(LOGGING_CONFIG)을 적용해
  핸들러를 새로 만든다 → 그 기본 설정의 형식도 바꿔 둔다.
  (터미널(TTY)에서 띄우면 fastapi-cli 가 rich 로그 설정을 따로 넘기므로 이때는 적용되지 않는다.)
"""

import logging
from datetime import datetime

from uvicorn.config import LOGGING_CONFIG

from app.core.schemas import KST

APP_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
UVICORN_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


class KstFormatter(logging.Formatter):
    """asctime 을 서버 시간대와 관계없이 KST 로 찍는다 (컨테이너는 보통 UTC)."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        t = datetime.fromtimestamp(record.created, KST)
        return t.strftime(datefmt or "%Y-%m-%d %H:%M:%S") + f".{int(record.msecs):03d}"


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:  # 테스트(pytest)처럼 이미 핸들러가 있으면 건드리지 않는다
        handler = logging.StreamHandler()
        handler.setFormatter(KstFormatter(APP_FORMAT))
        root.addHandler(handler)

    # uvicorn 이 먼저 로그를 설정한 경우
    for name in UVICORN_LOGGERS:
        for handler in logging.getLogger(name).handlers:
            handler.setFormatter(KstFormatter(UVICORN_FORMAT))
    # fastapi run/dev 처럼 앱을 불러온 뒤에 uvicorn 이 기본 설정을 적용하는 경우.
    # uvicorn.run() 의 기본 인자가 이 dict 객체라서 안의 값을 바꿔야 반영된다.
    kst = {"()": f"{__name__}.KstFormatter", "fmt": UVICORN_FORMAT}
    LOGGING_CONFIG["formatters"]["default"] = kst
    LOGGING_CONFIG["formatters"]["access"] = dict(kst)

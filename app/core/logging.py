"""로그 형식: 모든 줄 앞에 KST 시각을 붙인다.

서버 로그(docker logs)로 제보 시각·AI 생성 시간을 맞춰 보려면 시각이 필요하다.
uvicorn 접근 로그(요청 한 줄씩)는 uvicorn 이 앱을 불러오기 전에 핸들러를 만들어 두므로,
앱을 불러올 때 그 핸들러의 형식만 바꾼다.
"""

import logging
from datetime import datetime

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
    for name in UVICORN_LOGGERS:
        for handler in logging.getLogger(name).handlers:
            handler.setFormatter(KstFormatter(UVICORN_FORMAT))

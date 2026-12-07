import logging
import logging.config
from datetime import UTC, datetime

from uvicorn.config import LOGGING_CONFIG

from app.core.logging import KstFormatter, setup_logging


def test_log_time_is_kst():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
    record.created = datetime(2026, 12, 7, 4, 59, 39, tzinfo=UTC).timestamp()
    record.msecs = 577

    line = KstFormatter("%(asctime)s %(message)s").format(record)

    assert line == "2026-12-07 13:59:39.577 msg"


def test_uvicorn_logs_keep_kst_when_configured_after_app_import():
    # fastapi run 순서: 앱 import(setup_logging) → uvicorn 이 기본 설정 적용
    setup_logging()
    logging.config.dictConfig(LOGGING_CONFIG)

    for name in ("uvicorn", "uvicorn.access"):
        handlers = logging.getLogger(name).handlers
        assert handlers
        assert all(isinstance(h.formatter, KstFormatter) for h in handlers)


def test_uvicorn_access_line_has_time_and_request():
    setup_logging()
    logging.config.dictConfig(LOGGING_CONFIG)
    formatter = logging.getLogger("uvicorn.access").handlers[0].formatter
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", "/health", "1.1", 200),
        None,
    )
    record.created = datetime(2026, 12, 7, 4, 59, 39, tzinfo=UTC).timestamp()
    record.msecs = 0

    line = formatter.format(record)

    assert line == '2026-12-07 13:59:39.000 INFO    1.2.3.4:5 - "GET /health HTTP/1.1" 200'

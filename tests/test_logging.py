import logging
from datetime import UTC, datetime

from app.core.logging import KstFormatter


def test_log_time_is_kst():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
    record.created = datetime(2026, 12, 7, 4, 59, 39, tzinfo=UTC).timestamp()
    record.msecs = 577

    line = KstFormatter("%(asctime)s %(message)s").format(record)

    assert line == "2026-12-07 13:59:39.577 msg"

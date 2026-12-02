"""제보 상태 전이. reports.status 는 반드시 change_status() 로만 바꾼다.

unreviewed → reviewing → in_progress → done
(앞 단계 건너뛰기는 허용, 뒤로 가기·done 이후 변경은 불가)
"""

from datetime import UTC, datetime

from app.core.errors import AppError, ErrorCode
from app.reports.models import Report, ReportStatus

_ORDER = [
    ReportStatus.UNREVIEWED,
    ReportStatus.REVIEWING,
    ReportStatus.IN_PROGRESS,
    ReportStatus.DONE,
]


def can_change(current: ReportStatus, new: ReportStatus) -> bool:
    return _ORDER.index(new) > _ORDER.index(current)


def change_status(report: Report, new: ReportStatus) -> bool:
    """상태를 바꾸고 관련 시각을 기록한다. 바뀌었으면 True, 이미 같은 상태면 False.

    - 완료(done)된 제보 변경, 이전 단계로 되돌리기 → 409 INVALID_STATE
    - 타임라인 이벤트는 기록하지 않는다. 상황에 맞는 이벤트를 호출한 쪽에서 add_event() 로 남긴다.
    - commit 은 호출한 쪽에서 한다.
    """
    current = report.status
    if current == new:
        return False
    if current == ReportStatus.DONE:
        raise AppError(ErrorCode.INVALID_STATE, "완료된 제보는 상태를 바꿀 수 없습니다.")
    if not can_change(current, new):
        raise AppError(ErrorCode.INVALID_STATE, f"'{current}'에서 '{new}'로 바꿀 수 없습니다.")

    now = datetime.now(UTC)
    if new != ReportStatus.UNREVIEWED and report.acknowledged_at is None:
        report.acknowledged_at = now
    if new == ReportStatus.DONE:
        report.completed_at = now
    report.status = new
    return True

from typing import Annotated

from pydantic import ConfigDict, Field, StrictBool, StringConstraints

from app.core.schemas import KSTDatetime, Schema, UserRef
from app.reports.models import ReportStatus
from app.users.models import UserRole

Phone = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=20,
        pattern=r"^[0-9+(). -]*[0-9][0-9+(). -]*$",
    ),
]


class UserNotifyResponse(Schema):
    status_change: bool
    info_request: bool


class UserNotifyUpdate(Schema):
    model_config = ConfigDict(extra="forbid")

    status_change: StrictBool = True
    info_request: StrictBool = True


class UserProfileUpdate(Schema):
    model_config = ConfigDict(extra="forbid")

    phone: Phone | None = None
    notify: UserNotifyUpdate = Field(default_factory=UserNotifyUpdate)


class UserProfileResponse(UserRef):
    role: UserRole
    team: str | None
    site: str | None
    phone: str | None
    notify: UserNotifyResponse


class UserSummaryCounts(Schema):
    unreviewed: int
    in_progress: int


class UserSummaryReport(Schema):
    id: str
    title: str | None
    location: str
    status: ReportStatus
    created_at: KSTDatetime


class UserSummaryResponse(Schema):
    counts: UserSummaryCounts
    recent: list[UserSummaryReport]

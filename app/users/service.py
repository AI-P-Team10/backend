from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.reports.models import Report, ReportStatus
from app.users.models import Site, User
from app.users.schemas import (
    UserNotifyResponse,
    UserProfileResponse,
    UserProfileUpdate,
    UserSummaryCounts,
    UserSummaryReport,
    UserSummaryResponse,
)


async def get_profile(db: AsyncSession, user: User) -> UserProfileResponse:
    site = await db.get(Site, user.site_id) if user.site_id is not None else None
    return UserProfileResponse(
        id=user.id,
        name=user.name,
        role=user.role,
        team=user.team,
        site=site.name if site else None,
        phone=user.phone,
        notify=UserNotifyResponse(
            status_change=user.notify_status_change,
            info_request=user.notify_info_request,
        ),
    )


async def update_profile(
    db: AsyncSession, user: User, data: UserProfileUpdate
) -> UserProfileResponse:
    values: dict[str, str | bool | None] = {}
    if "phone" in data.model_fields_set:
        values["phone"] = data.phone
    if "status_change" in data.notify.model_fields_set:
        values["notify_status_change"] = data.notify.status_change
    if "info_request" in data.notify.model_fields_set:
        values["notify_info_request"] = data.notify.info_request

    if values:
        updated = await db.scalar(
            update(User)
            .where(User.id == user.id)
            .values(**values)
            .returning(User)
            .execution_options(populate_existing=True)
        )
        if updated is None:
            raise AppError(ErrorCode.UNAUTHORIZED, "로그인이 필요합니다.")
        user = updated
        await db.commit()

    return await get_profile(db, user)


async def get_summary(db: AsyncSession, user: User) -> UserSummaryResponse:
    conditions = (Report.reporter_id == user.id, Report.is_draft.is_(False))
    counts = await db.execute(
        select(
            func.count().filter(Report.status == ReportStatus.UNREVIEWED).label("unreviewed"),
            func.count()
            .filter(Report.status.in_((ReportStatus.REVIEWING, ReportStatus.IN_PROGRESS)))
            .label("in_progress"),
        ).where(*conditions)
    )
    recent = await db.execute(
        select(
            Report.code.label("id"),
            Report.title,
            Report.location_text.label("location"),
            Report.status,
            Report.created_at,
        )
        .where(*conditions)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(5)
    )
    return UserSummaryResponse(
        counts=UserSummaryCounts.model_validate(counts.mappings().one()),
        recent=[UserSummaryReport.model_validate(row) for row in recent.mappings()],
    )

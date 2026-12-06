from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.users.models import Site, User
from app.users.schemas import UserNotifyResponse, UserProfileResponse, UserProfileUpdate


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

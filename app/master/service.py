from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.master.models import Equipment, Location
from app.master.schemas import (
    EquipmentListResponse,
    EquipmentResponse,
    LocationListResponse,
    LocationResponse,
)
from app.users.models import User

MAX_LOCATION_ID = 2**31 - 1  # locations.id is a PostgreSQL INTEGER.


async def list_locations(db: AsyncSession, user: User) -> LocationListResponse:
    locations = await db.scalars(
        select(Location)
        .where(Location.site_id == user.site_id)
        .order_by(Location.name, Location.id)
    )
    return LocationListResponse(items=[LocationResponse.model_validate(row) for row in locations])


async def list_equipment(db: AsyncSession, user: User, location_id: int) -> EquipmentListResponse:
    location = await db.get(Location, location_id) if location_id <= MAX_LOCATION_ID else None
    if location is None:
        raise AppError(ErrorCode.NOT_FOUND, "위치를 찾을 수 없습니다.")
    if location.site_id != user.site_id:
        raise AppError(ErrorCode.FORBIDDEN, "다른 사업장의 위치입니다.")

    equipment = await db.scalars(
        select(Equipment).where(Equipment.location_id == location.id).order_by(Equipment.id)
    )
    return EquipmentListResponse(items=[EquipmentResponse.model_validate(row) for row in equipment])

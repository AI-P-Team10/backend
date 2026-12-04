from typing import Annotated

from fastapi import APIRouter, Query

from app.auth.dependencies import CurrentUser
from app.db.session import DbSession
from app.master import service
from app.master.schemas import EquipmentListResponse, LocationListResponse

router = APIRouter(tags=["master"])


@router.get("/locations", summary="사업장 위치 목록")
async def list_locations(user: CurrentUser, db: DbSession) -> LocationListResponse:
    return await service.list_locations(db, user)


@router.get("/equipment", summary="위치별 설비 목록")
async def list_equipment(
    location_id: Annotated[int, Query(gt=0)], user: CurrentUser, db: DbSession
) -> EquipmentListResponse:
    return await service.list_equipment(db, user, location_id)

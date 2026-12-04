from app.core.schemas import Schema


class LocationResponse(Schema):
    id: int
    name: str


class LocationListResponse(Schema):
    items: list[LocationResponse]


class EquipmentResponse(Schema):
    id: int
    location_id: int
    name: str


class EquipmentListResponse(Schema):
    items: list[EquipmentResponse]

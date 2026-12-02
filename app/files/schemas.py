from app.core.schemas import Schema
from app.files.models import File
from app.files.service import file_url


class FileResponse(Schema):
    id: int
    url: str
    mime: str
    size: int

    @classmethod
    def from_model(cls, file: File) -> "FileResponse":
        return cls(id=file.id, url=file_url(file.id), mime=file.mime, size=file.size)

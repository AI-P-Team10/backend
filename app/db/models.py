"""모든 ORM 모델 등록 모듈.

Alembic autogenerate 와 SQLAlchemy 매퍼 구성이 전체 모델을 알 수 있도록 여기서 한 번에 import 한다.
새 도메인 모델을 만들면 이 파일에 추가한다.
"""

from app.actions.models import Action
from app.ai_reports.models import AiReport
from app.auth.models import RefreshToken
from app.db.base import Base
from app.files.models import File
from app.info_requests.models import InfoRequest, InfoResponse
from app.master.models import Equipment, Location
from app.reports.models import Report
from app.timeline.models import TimelineEvent
from app.users.models import Site, User

__all__ = [
    "Action",
    "AiReport",
    "Base",
    "Equipment",
    "File",
    "InfoRequest",
    "InfoResponse",
    "Location",
    "RefreshToken",
    "Report",
    "Site",
    "TimelineEvent",
    "User",
]

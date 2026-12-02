from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """모든 ORM 모델의 베이스. 새 도메인 모델은 이 클래스를 상속하고
    alembic/env.py 에서 import 해야 autogenerate 대상이 된다."""

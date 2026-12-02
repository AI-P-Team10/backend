from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import DateTime, Enum, MetaData, func
from sqlalchemy.orm import DeclarativeBase, MappedColumn, mapped_column

# 제약조건 이름 규칙 (Alembic 마이그레이션에서 이름이 일정하게 생성되도록)
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """모든 ORM 모델의 베이스.

    새 모델을 추가하면 app/db/models.py 에도 import 해야 Alembic autogenerate 대상이 된다.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def str_enum(enum_cls: type[PyEnum], name: str) -> Enum:
    """Python Enum 을 DB 에 값(value) 문자열로 저장한다.

    PostgreSQL native enum 대신 VARCHAR + CHECK 로 만들어 값 추가 시 마이그레이션이 단순하다.
    """
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


def created_at_column() -> MappedColumn[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

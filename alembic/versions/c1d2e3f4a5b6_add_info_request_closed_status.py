"""add closed to info_request_status

Revision ID: c1d2e3f4a5b6
Revises: 517a1434a283
Create Date: 2026-12-05 18:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1d2e3f4a5b6"
down_revision: str | Sequence[str] | None = "517a1434a283"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 이름 규칙(ck_<table>_<name>)이 다시 붙지 않게 op.f() 로 감싼다
_CK = "ck_info_requests_info_request_status"


def upgrade() -> None:
    op.drop_constraint(op.f(_CK), "info_requests", type_="check")
    op.create_check_constraint(
        op.f(_CK), "info_requests", "status IN ('open', 'answered', 'closed')"
    )


def downgrade() -> None:
    op.execute("UPDATE info_requests SET status = 'open' WHERE status = 'closed'")
    op.drop_constraint(op.f(_CK), "info_requests", type_="check")
    op.create_check_constraint(op.f(_CK), "info_requests", "status IN ('open', 'answered')")

"""a first approver on large payments, so a second person can finish them (bound B11)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("approval_queue", sa.Column("first_approver", sa.String(), nullable=True))
    op.add_column("approval_queue", sa.Column("first_approved_at", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("approval_queue") as table:
        table.drop_column("first_approved_at")
        table.drop_column("first_approver")

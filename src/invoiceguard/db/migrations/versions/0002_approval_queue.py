"""approval queue, approved instructions and kill switches (Phase 8)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "approval_queue",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("batch", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.String(), nullable=False),
        sa.Column("vendor_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("release_paise", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("document", sa.JSON(), nullable=False),
        sa.Column("decision_hash", sa.String(length=64), nullable=False),
        sa.Column("decided_by", sa.String(), nullable=True),
        sa.Column("decided_at", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("batch", "invoice_id"),
    )
    with op.batch_alter_table("approval_queue", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_approval_queue_batch"), ["batch"], unique=False)
    op.create_table(
        "approved_instructions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("queue_item_id", sa.Integer(), nullable=False),
        sa.Column("batch", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.String(), nullable=False),
        sa.Column("vendor_id", sa.String(), nullable=False),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("decision_hash", sa.String(length=64), nullable=False),
        sa.Column("approver", sa.String(), nullable=False),
        sa.Column("approved_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["queue_item_id"], ["approval_queue.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("queue_item_id"),
    )
    with op.batch_alter_table("approved_instructions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_approved_instructions_batch"), ["batch"], unique=False)
    op.create_table(
        "kill_switches",
        sa.Column("batch", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("set_by", sa.String(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("set_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("batch"),
    )


def downgrade() -> None:
    op.drop_table("kill_switches")
    with op.batch_alter_table("approved_instructions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_approved_instructions_batch"))
    op.drop_table("approved_instructions")
    with op.batch_alter_table("approval_queue", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_approval_queue_batch"))
    op.drop_table("approval_queue")

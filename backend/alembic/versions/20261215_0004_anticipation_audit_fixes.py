"""Add settlement_group_id on loan payments/adjustments and device capabilities.

Revision ID: 20261215_0004
Revises: 20261211_0003
Create Date: 2026-12-15 14:15:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261215_0004"
down_revision = "20261211_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("loan_payments") as batch_op:
        batch_op.add_column(sa.Column("settlement_group_id", sa.String(length=36), nullable=True))
        batch_op.create_index("ix_loan_payments_settlement_group_id", ["settlement_group_id"])

    with op.batch_alter_table("loan_adjustments") as batch_op:
        batch_op.add_column(sa.Column("settlement_group_id", sa.String(length=36), nullable=True))
        batch_op.create_index("ix_loan_adjustments_settlement_group_id", ["settlement_group_id"])

    with op.batch_alter_table("devices") as batch_op:
        batch_op.add_column(sa.Column("capabilities_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("devices") as batch_op:
        batch_op.drop_column("capabilities_json")

    with op.batch_alter_table("loan_adjustments") as batch_op:
        batch_op.drop_index("ix_loan_adjustments_settlement_group_id")
        batch_op.drop_column("settlement_group_id")

    with op.batch_alter_table("loan_payments") as batch_op:
        batch_op.drop_index("ix_loan_payments_settlement_group_id")
        batch_op.drop_column("settlement_group_id")

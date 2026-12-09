"""Add calendar and business-day policy columns to recurring_rules.

Revision ID: 20261210_0002
Revises: 20261209_0001
Create Date: 2026-12-10 12:00:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261210_0002"
down_revision = "20261209_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recurring_rules") as batch_op:
        batch_op.add_column(
            sa.Column("schedule_mode", sa.String(length=24), nullable=False, server_default="FIXED_DAY")
        )
        batch_op.add_column(
            sa.Column("business_day_adjustment", sa.String(length=24), nullable=False, server_default="NONE")
        )
        batch_op.add_column(sa.Column("business_day_index", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("holiday_calendar", sa.String(length=24), nullable=False, server_default="BR_NATIONAL")
        )
        batch_op.create_check_constraint(
            "ck_recurring_rules_business_day_index_range",
            "business_day_index IS NULL OR (business_day_index BETWEEN 1 AND 23)",
        )


def downgrade() -> None:
    with op.batch_alter_table("recurring_rules") as batch_op:
        batch_op.drop_constraint("ck_recurring_rules_business_day_index_range", type_="check")
        batch_op.drop_column("holiday_calendar")
        batch_op.drop_column("business_day_index")
        batch_op.drop_column("business_day_adjustment")
        batch_op.drop_column("schedule_mode")

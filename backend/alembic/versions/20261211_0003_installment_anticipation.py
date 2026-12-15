"""Add credit card and loan installment anticipation tables and adjustment links.

Revision ID: 20261211_0003
Revises: 20261210_0002
Create Date: 2026-12-11 11:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261211_0003"
down_revision = "20261210_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_installment_anticipations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("purchase_id", sa.String(length=36), nullable=False),
        sa.Column("card_id", sa.String(length=36), nullable=False),
        sa.Column("target_invoice_id", sa.String(length=36), nullable=False),
        sa.Column("target_cycle", sa.String(length=7), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("nominal_total_cents", sa.BigInteger(), nullable=False),
        sa.Column("discount_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("net_total_cents", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ACTIVE"),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "nominal_total_cents BETWEEN 1 AND 99999999999",
            name="ck_credit_installment_anticipations_nominal_positive_bounds",
        ),
        sa.CheckConstraint(
            "discount_cents >= 0 AND discount_cents <= nominal_total_cents",
            name="ck_credit_installment_anticipations_discount_bounds",
        ),
        sa.CheckConstraint(
            "net_total_cents >= 0 AND net_total_cents = nominal_total_cents - discount_cents",
            name="ck_credit_installment_anticipations_net_exact",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVERSED')",
            name="ck_credit_installment_anticipations_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["purchase_id"],
            ["credit_purchases.id"],
            name="fk_cc_anticipations_purchase_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["card_id"],
            ["credit_cards.id"],
            name="fk_cc_anticipations_card_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_invoice_id"],
            ["invoices.id"],
            name="fk_cc_anticipations_target_invoice_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_credit_installment_anticipations"),
    )
    op.create_index("ix_cc_anticipations_purchase_id", "credit_installment_anticipations", ["purchase_id"])
    op.create_index("ix_cc_anticipations_card_id", "credit_installment_anticipations", ["card_id"])
    op.create_index("ix_cc_anticipations_target_invoice_id", "credit_installment_anticipations", ["target_invoice_id"])
    op.create_index("ix_cc_anticipations_status", "credit_installment_anticipations", ["status"])

    op.create_table(
        "credit_installment_anticipation_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("anticipation_id", sa.String(length=36), nullable=False),
        sa.Column("installment_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("from_invoice_id", sa.String(length=36), nullable=False),
        sa.Column("from_cycle", sa.String(length=7), nullable=False),
        sa.Column("to_invoice_id", sa.String(length=36), nullable=False),
        sa.Column("to_cycle", sa.String(length=7), nullable=False),
        sa.Column("nominal_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("discount_allocated_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("net_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "nominal_amount_cents BETWEEN 1 AND 99999999999",
            name="ck_credit_installment_anticipation_items_nominal_positive_bounds",
        ),
        sa.CheckConstraint(
            "discount_allocated_cents >= 0 AND discount_allocated_cents <= nominal_amount_cents",
            name="ck_credit_installment_anticipation_items_discount_bounds",
        ),
        sa.CheckConstraint(
            "net_amount_cents >= 0 AND net_amount_cents = nominal_amount_cents - discount_allocated_cents",
            name="ck_credit_installment_anticipation_items_net_exact",
        ),
        sa.ForeignKeyConstraint(
            ["anticipation_id"],
            ["credit_installment_anticipations.id"],
            name="fk_cc_ant_items_anticipation_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["installment_id"],
            ["credit_installments.id"],
            name="fk_cc_ant_items_installment_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["from_invoice_id"],
            ["invoices.id"],
            name="fk_cc_ant_items_from_invoice_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["to_invoice_id"],
            ["invoices.id"],
            name="fk_cc_ant_items_to_invoice_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_credit_installment_anticipation_items"),
        sa.UniqueConstraint("anticipation_id", "installment_id", name="uq_cc_ant_items_ant_inst"),
    )
    op.create_index("ix_cc_ant_items_anticipation_id", "credit_installment_anticipation_items", ["anticipation_id"])
    op.create_index("ix_cc_ant_items_installment_id", "credit_installment_anticipation_items", ["installment_id"])

    op.create_table(
        "loan_installment_anticipations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("loan_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("nominal_total_cents", sa.BigInteger(), nullable=False),
        sa.Column("actual_pay_cents", sa.BigInteger(), nullable=False),
        sa.Column("discount_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ACTIVE"),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "nominal_total_cents BETWEEN 1 AND 99999999999",
            name="ck_loan_installment_anticipations_nominal_positive_bounds",
        ),
        sa.CheckConstraint(
            "actual_pay_cents BETWEEN 1 AND 99999999999",
            name="ck_loan_installment_anticipations_actual_pay_positive_bounds",
        ),
        sa.CheckConstraint(
            "discount_cents >= 0 AND discount_cents = nominal_total_cents - actual_pay_cents",
            name="ck_loan_installment_anticipations_discount_exact",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'REVERSED')",
            name="ck_loan_installment_anticipations_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loans.id"],
            name="fk_loan_anticipations_loan_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_loan_anticipations_account_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_loan_installment_anticipations"),
    )
    op.create_index("ix_loan_anticipations_loan_id", "loan_installment_anticipations", ["loan_id"])
    op.create_index("ix_loan_anticipations_account_id", "loan_installment_anticipations", ["account_id"])
    op.create_index("ix_loan_anticipations_status", "loan_installment_anticipations", ["status"])

    op.create_table(
        "loan_installment_anticipation_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("anticipation_id", sa.String(length=36), nullable=False),
        sa.Column("installment_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("nominal_remaining_cents", sa.BigInteger(), nullable=False),
        sa.Column("paid_cents", sa.BigInteger(), nullable=False),
        sa.Column("discount_cents", sa.BigInteger(), nullable=False),
        sa.Column("payment_id", sa.String(length=36), nullable=True),
        sa.Column("cash_transaction_id", sa.String(length=36), nullable=True),
        sa.Column("adjustment_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "nominal_remaining_cents BETWEEN 1 AND 99999999999",
            name="ck_loan_installment_anticipation_items_nominal_positive_bounds",
        ),
        sa.CheckConstraint(
            "paid_cents >= 0 AND discount_cents >= 0",
            name="ck_loan_installment_anticipation_items_non_negative_parts",
        ),
        sa.CheckConstraint(
            "paid_cents + discount_cents = nominal_remaining_cents",
            name="ck_loan_installment_anticipation_items_parts_sum_exact",
        ),
        sa.ForeignKeyConstraint(
            ["anticipation_id"],
            ["loan_installment_anticipations.id"],
            name="fk_loan_ant_items_anticipation_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["installment_id"],
            ["loan_installments.id"],
            name="fk_loan_ant_items_installment_id",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_loan_installment_anticipation_items"),
        sa.UniqueConstraint("anticipation_id", "installment_id", name="uq_loan_ant_items_ant_inst"),
    )
    op.create_index("ix_loan_ant_items_anticipation_id", "loan_installment_anticipation_items", ["anticipation_id"])
    op.create_index("ix_loan_ant_items_installment_id", "loan_installment_anticipation_items", ["installment_id"])

    with op.batch_alter_table("credit_adjustments") as batch_op:
        batch_op.add_column(sa.Column("installment_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("anticipation_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column("kind", sa.String(length=24), nullable=False, server_default="REFUND")
        )
        batch_op.create_foreign_key(
            "fk_credit_adjustments_installment_id",
            "credit_installments",
            ["installment_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_foreign_key(
            "fk_credit_adjustments_anticipation_id",
            "credit_installment_anticipations",
            ["anticipation_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_credit_adjustments_kind_valid",
            "kind IN ('REFUND', 'ANTICIPATION_DISCOUNT')",
        )
        batch_op.create_index("ix_credit_adjustments_installment_id", ["installment_id"])
        batch_op.create_index("ix_credit_adjustments_anticipation_id", ["anticipation_id"])

    with op.batch_alter_table("loan_payments") as batch_op:
        batch_op.add_column(sa.Column("anticipation_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_loan_payments_anticipation_id",
            "loan_installment_anticipations",
            ["anticipation_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index("ix_loan_payments_anticipation_id", ["anticipation_id"])

    with op.batch_alter_table("loan_adjustments") as batch_op:
        batch_op.add_column(sa.Column("anticipation_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_loan_adjustments_anticipation_id",
            "loan_installment_anticipations",
            ["anticipation_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index("ix_loan_adjustments_anticipation_id", ["anticipation_id"])


def downgrade() -> None:
    with op.batch_alter_table("loan_adjustments") as batch_op:
        batch_op.drop_index("ix_loan_adjustments_anticipation_id")
        batch_op.drop_constraint("fk_loan_adjustments_anticipation_id", type_="foreignkey")
        batch_op.drop_column("anticipation_id")

    with op.batch_alter_table("loan_payments") as batch_op:
        batch_op.drop_index("ix_loan_payments_anticipation_id")
        batch_op.drop_constraint("fk_loan_payments_anticipation_id", type_="foreignkey")
        batch_op.drop_column("anticipation_id")

    with op.batch_alter_table("credit_adjustments") as batch_op:
        batch_op.drop_index("ix_credit_adjustments_anticipation_id")
        batch_op.drop_index("ix_credit_adjustments_installment_id")
        batch_op.drop_constraint("ck_credit_adjustments_kind_valid", type_="check")
        batch_op.drop_constraint("fk_credit_adjustments_anticipation_id", type_="foreignkey")
        batch_op.drop_constraint("fk_credit_adjustments_installment_id", type_="foreignkey")
        batch_op.drop_column("kind")
        batch_op.drop_column("anticipation_id")
        batch_op.drop_column("installment_id")

    op.drop_index("ix_loan_ant_items_installment_id", table_name="loan_installment_anticipation_items")
    op.drop_index("ix_loan_ant_items_anticipation_id", table_name="loan_installment_anticipation_items")
    op.drop_table("loan_installment_anticipation_items")

    op.drop_index("ix_loan_anticipations_status", table_name="loan_installment_anticipations")
    op.drop_index("ix_loan_anticipations_account_id", table_name="loan_installment_anticipations")
    op.drop_index("ix_loan_anticipations_loan_id", table_name="loan_installment_anticipations")
    op.drop_table("loan_installment_anticipations")

    op.drop_index("ix_cc_ant_items_installment_id", table_name="credit_installment_anticipation_items")
    op.drop_index("ix_cc_ant_items_anticipation_id", table_name="credit_installment_anticipation_items")
    op.drop_table("credit_installment_anticipation_items")

    op.drop_index("ix_cc_anticipations_status", table_name="credit_installment_anticipations")
    op.drop_index("ix_cc_anticipations_target_invoice_id", table_name="credit_installment_anticipations")
    op.drop_index("ix_cc_anticipations_card_id", table_name="credit_installment_anticipations")
    op.drop_index("ix_cc_anticipations_purchase_id", table_name="credit_installment_anticipations")
    op.drop_table("credit_installment_anticipations")

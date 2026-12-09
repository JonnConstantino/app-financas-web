"""Foundation auth, device pairing, sync metadata, and Android-parity financial tables.

Revision ID: 20261209_0001
Revises:
Create Date: 2026-12-09 09:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261209_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- Auth & Device Tables ---
    op.create_table(
        "owner_accounts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("financial_timezone", sa.String(length=64), nullable=False, server_default="America/Sao_Paulo"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_owner_accounts"),
        sa.UniqueConstraint("username", name="uq_owner_accounts_username"),
    )

    op.create_table(
        "web_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["owner_accounts.id"], name="fk_web_sessions_owner_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_web_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_web_sessions_token_hash"),
    )
    op.create_index("ix_web_sessions_owner_id", "web_sessions", ["owner_id"])
    op.create_index("ix_web_sessions_expires_at", "web_sessions", ["expires_at"])

    op.create_table(
        "devices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False, server_default="android"),
        sa.Column("protocol_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("paired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_cursor", sa.BigInteger(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["owner_accounts.id"], name="fk_devices_owner_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_devices"),
        sa.UniqueConstraint("token_hash", name="uq_devices_token_hash"),
    )
    op.create_index("ix_devices_owner_id", "devices", ["owner_id"])
    op.create_index("ix_devices_revoked_at", "devices", ["revoked_at"])

    op.create_table(
        "pairing_codes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_device_id", sa.String(length=36), nullable=True),
        sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["owner_id"], ["owner_accounts.id"], name="fk_pairing_codes_owner_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["consumed_device_id"], ["devices.id"], name="fk_pairing_codes_consumed_device_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_pairing_codes"),
        sa.UniqueConstraint("code_hash", name="uq_pairing_codes_code_hash"),
    )
    op.create_index("ix_pairing_codes_owner_id", "pairing_codes", ["owner_id"])
    op.create_index("ix_pairing_codes_expires_at", "pairing_codes", ["expires_at"])

    # --- Sync Infrastructure Tables ---
    op.create_table(
        "dataset_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("epoch", sa.String(length=36), nullable=False),
        sa.Column("protocol_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("initialized", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("current_cursor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_dataset_state"),
        sa.UniqueConstraint("dataset_id", name="uq_dataset_state_dataset_id"),
    )

    op.create_table(
        "entity_revisions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_entity_revisions"),
        sa.UniqueConstraint("dataset_id", "entity_type", "entity_id", name="uq_entity_revisions_key"),
    )
    op.create_index("ix_entity_revisions_dataset_type", "entity_revisions", ["dataset_id", "entity_type"])

    op.create_table(
        "sync_operations",
        sa.Column("operation_id", sa.String(length=36), nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("epoch", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=True),
        sa.Column("command", sa.String(length=64), nullable=False),
        sa.Column("command_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("commit_cursor", sa.BigInteger(), nullable=True),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_sync_operations_device_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("operation_id", name="pk_sync_operations"),
    )
    op.create_index("ix_sync_operations_dataset_epoch", "sync_operations", ["dataset_id", "epoch"])
    op.create_index("ix_sync_operations_created_at", "sync_operations", ["created_at"])

    op.create_table(
        "sync_commits",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("dataset_id", sa.String(length=36), nullable=False),
        sa.Column("epoch", sa.String(length=36), nullable=False),
        sa.Column("cursor", sa.BigInteger(), nullable=False),
        sa.Column("operation_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["operation_id"], ["sync_operations.operation_id"], name="fk_sync_commits_operation_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_sync_commits_device_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_sync_commits"),
        sa.UniqueConstraint("dataset_id", "cursor", name="uq_sync_commits_dataset_cursor"),
        sa.UniqueConstraint("operation_id", name="uq_sync_commits_operation_id"),
    )
    op.create_index("ix_sync_commits_dataset_epoch_cursor", "sync_commits", ["dataset_id", "epoch", "cursor"])

    op.create_table(
        "sync_commit_changes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("commit_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("data_json", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["commit_id"], ["sync_commits.id"], name="fk_sync_commit_changes_commit_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_sync_commit_changes"),
        sa.UniqueConstraint("commit_id", "seq", name="uq_sync_commit_changes_commit_seq"),
    )
    op.create_index("ix_sync_commit_changes_entity", "sync_commit_changes", ["entity_type", "entity_id"])

    op.create_table(
        "reported_conflicts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=False),
        sa.Column("operation_id", sa.String(length=36), nullable=False),
        sa.Column("entity_type", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("command", sa.String(length=64), nullable=False),
        sa.Column("expected_revision", sa.BigInteger(), nullable=True),
        sa.Column("server_revision", sa.BigInteger(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], name="fk_reported_conflicts_device_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_reported_conflicts"),
        sa.UniqueConstraint("device_id", "operation_id", name="uq_reported_conflicts_device_op"),
    )
    op.create_index("ix_reported_conflicts_resolved", "reported_conflicts", ["resolved"])

    # --- Financial Domain Tables (Android Parity @ 82578f4c3efba87484865dfa2739691d165bf4f6) ---
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("opening_balance_cents", sa.BigInteger(), nullable=False),
        sa.Column("opening_date", sa.Date(), nullable=False),
        sa.Column("color_hex", sa.BigInteger(), nullable=False),
        sa.Column("icon_name", sa.String(length=64), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("opening_balance_cents BETWEEN -99999999999 AND 99999999999", name="ck_accounts_opening_balance_bounds"),
        sa.PrimaryKeyConstraint("id", name="pk_accounts"),
    )
    op.create_index("ix_accounts_archived", "accounts", ["archived"])

    op.create_table(
        "categories",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("color_hex", sa.BigInteger(), nullable=False),
        sa.Column("icon_name", sa.String(length=64), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_categories"),
    )
    op.create_index("ix_categories_type_archived", "categories", ["type", "archived"])
    op.create_index(
        "uq_categories_active_type_lower_name",
        "categories",
        ["type", sa.text("lower(trim(name))")],
        unique=True,
        postgresql_where=sa.text("archived = false"),
        sqlite_where=sa.text("archived = 0"),
    )

    op.create_table(
        "credit_cards",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("limit_cents", sa.BigInteger(), nullable=True),
        sa.Column("closing_day", sa.Integer(), nullable=False),
        sa.Column("due_day", sa.Integer(), nullable=False),
        sa.Column("color_hex", sa.BigInteger(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("closing_day BETWEEN 1 AND 31", name="ck_credit_cards_closing_day_range"),
        sa.CheckConstraint("due_day BETWEEN 1 AND 31", name="ck_credit_cards_due_day_range"),
        sa.CheckConstraint("limit_cents IS NULL OR (limit_cents BETWEEN 1 AND 99999999999)", name="ck_credit_cards_limit_bounds"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_credit_cards_account_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_credit_cards"),
    )
    op.create_index("ix_credit_cards_account_id", "credit_cards", ["account_id"])
    op.create_index("ix_credit_cards_archived", "credit_cards", ["archived"])

    op.create_table(
        "transactions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.String(length=36), nullable=True),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=True),
        sa.Column("source_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_transactions_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_transactions_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], name="fk_transactions_category_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_transactions"),
    )
    op.create_index("ix_transactions_account_id", "transactions", ["account_id"])
    op.create_index("ix_transactions_category_id", "transactions", ["category_id"])
    op.create_index("ix_transactions_date", "transactions", ["date"])
    op.create_index("ix_transactions_type", "transactions", ["type"])
    op.create_index("ix_transactions_source", "transactions", ["source_type", "source_id"])

    op.create_table(
        "transfers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("from_account_id", sa.String(length=36), nullable=False),
        sa.Column("to_account_id", sa.String(length=36), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("out_transaction_id", sa.String(length=36), nullable=False),
        sa.Column("in_transaction_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("from_account_id <> to_account_id", name="ck_transfers_distinct_accounts"),
        sa.CheckConstraint("out_transaction_id <> in_transaction_id", name="ck_transfers_distinct_transactions"),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_transfers_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["from_account_id"], ["accounts.id"], name="fk_transfers_from_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["to_account_id"], ["accounts.id"], name="fk_transfers_to_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["out_transaction_id"], ["transactions.id"], name="fk_transfers_out_transaction_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["in_transaction_id"], ["transactions.id"], name="fk_transfers_in_transaction_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_transfers"),
        sa.UniqueConstraint("out_transaction_id", name="uq_transfers_out_transaction_id"),
        sa.UniqueConstraint("in_transaction_id", name="uq_transfers_in_transaction_id"),
    )
    op.create_index("ix_transfers_from_account_id", "transfers", ["from_account_id"])
    op.create_index("ix_transfers_to_account_id", "transfers", ["to_account_id"])
    op.create_index("ix_transfers_date", "transfers", ["date"])

    op.create_table(
        "credit_purchases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("card_id", sa.String(length=36), nullable=False),
        sa.Column("category_id", sa.String(length=36), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("total_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("installment_count", sa.Integer(), nullable=False),
        sa.Column("first_cycle", sa.String(length=7), nullable=False),
        sa.Column("historical_paid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("total_cents BETWEEN 1 AND 99999999999", name="ck_credit_purchases_total_positive_bounds"),
        sa.CheckConstraint("installment_count BETWEEN 1 AND 120", name="ck_credit_purchases_installment_count_range"),
        sa.CheckConstraint("historical_paid_count >= 0 AND historical_paid_count <= installment_count", name="ck_credit_purchases_historical_paid_range"),
        sa.ForeignKeyConstraint(["card_id"], ["credit_cards.id"], name="fk_credit_purchases_card_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], name="fk_credit_purchases_category_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_credit_purchases"),
    )
    op.create_index("ix_credit_purchases_card_id", "credit_purchases", ["card_id"])
    op.create_index("ix_credit_purchases_category_id", "credit_purchases", ["category_id"])
    op.create_index("ix_credit_purchases_date", "credit_purchases", ["date"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("card_id", sa.String(length=36), nullable=False),
        sa.Column("cycle", sa.String(length=7), nullable=False),
        sa.Column("closing_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["card_id"], ["credit_cards.id"], name="fk_invoices_card_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_invoices"),
        sa.UniqueConstraint("card_id", "cycle", name="uq_invoices_card_cycle"),
    )
    op.create_index("ix_invoices_due_date", "invoices", ["due_date"])
    op.create_index("ix_invoices_closing_date", "invoices", ["closing_date"])

    op.create_table(
        "credit_installments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("purchase_id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("historical_paid_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_credit_installments_amount_positive_bounds"),
        sa.CheckConstraint("historical_paid_cents >= 0 AND historical_paid_cents <= amount_cents", name="ck_credit_installments_historical_paid_bounds"),
        sa.ForeignKeyConstraint(["purchase_id"], ["credit_purchases.id"], name="fk_credit_installments_purchase_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_credit_installments_invoice_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_credit_installments"),
        sa.UniqueConstraint("purchase_id", "sequence", name="uq_credit_installments_purchase_seq"),
    )
    op.create_index("ix_credit_installments_invoice_id", "credit_installments", ["invoice_id"])

    op.create_table(
        "invoice_payments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("cash_transaction_id", sa.String(length=36), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_invoice_payments_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_invoice_payments_invoice_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_invoice_payments_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["cash_transaction_id"], ["transactions.id"], name="fk_invoice_payments_cash_transaction_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_payments"),
        sa.UniqueConstraint("cash_transaction_id", name="uq_invoice_payments_cash_transaction_id"),
    )
    op.create_index("ix_invoice_payments_invoice_id", "invoice_payments", ["invoice_id"])
    op.create_index("ix_invoice_payments_account_id", "invoice_payments", ["account_id"])
    op.create_index("ix_invoice_payments_date", "invoice_payments", ["date"])

    op.create_table(
        "invoice_allocations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("payment_id", sa.String(length=36), nullable=False),
        sa.Column("installment_id", sa.String(length=36), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_invoice_allocations_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["payment_id"], ["invoice_payments.id"], name="fk_invoice_allocations_payment_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["installment_id"], ["credit_installments.id"], name="fk_invoice_allocations_installment_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_invoice_allocations"),
    )
    op.create_index("ix_invoice_allocations_payment_id", "invoice_allocations", ["payment_id"])
    op.create_index("ix_invoice_allocations_installment_id", "invoice_allocations", ["installment_id"])

    op.create_table(
        "credit_adjustments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("purchase_id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_credit_adjustments_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["purchase_id"], ["credit_purchases.id"], name="fk_credit_adjustments_purchase_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], name="fk_credit_adjustments_invoice_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_credit_adjustments"),
    )
    op.create_index("ix_credit_adjustments_purchase_id", "credit_adjustments", ["purchase_id"])
    op.create_index("ix_credit_adjustments_invoice_id", "credit_adjustments", ["invoice_id"])
    op.create_index("ix_credit_adjustments_date", "credit_adjustments", ["date"])

    op.create_table(
        "loans",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("lender", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("principal_cents", sa.BigInteger(), nullable=True),
        sa.Column("total_contracted_cents", sa.BigInteger(), nullable=False),
        sa.Column("interest_and_fees_cents", sa.BigInteger(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("received_account_id", sa.String(length=36), nullable=True),
        sa.Column("default_payer_account_id", sa.String(length=36), nullable=True),
        sa.Column("installment_count", sa.Integer(), nullable=False),
        sa.Column("historical_paid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_preexisting", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("disbursement_transaction_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("total_contracted_cents BETWEEN 1 AND 99999999999", name="ck_loans_total_positive_bounds"),
        sa.CheckConstraint("principal_cents IS NULL OR (principal_cents BETWEEN 1 AND 99999999999)", name="ck_loans_principal_bounds"),
        sa.CheckConstraint("installment_count >= 1", name="ck_loans_installment_count_positive"),
        sa.ForeignKeyConstraint(["received_account_id"], ["accounts.id"], name="fk_loans_received_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["default_payer_account_id"], ["accounts.id"], name="fk_loans_default_payer_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["disbursement_transaction_id"], ["transactions.id"], name="fk_loans_disbursement_transaction_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_loans"),
        sa.UniqueConstraint("disbursement_transaction_id", name="uq_loans_disbursement_transaction_id"),
    )
    op.create_index("ix_loans_received_account_id", "loans", ["received_account_id"])
    op.create_index("ix_loans_default_payer_account_id", "loans", ["default_payer_account_id"])

    op.create_table(
        "loan_installments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("loan_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("historical_paid_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_loan_installments_amount_positive_bounds"),
        sa.CheckConstraint("historical_paid_cents >= 0 AND historical_paid_cents <= amount_cents", name="ck_loan_installments_historical_paid_bounds"),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"], name="fk_loan_installments_loan_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_loan_installments"),
        sa.UniqueConstraint("loan_id", "sequence", name="uq_loan_installments_loan_seq"),
    )
    op.create_index("ix_loan_installments_due_date", "loan_installments", ["due_date"])

    op.create_table(
        "loan_payments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("installment_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("time", sa.Time(), nullable=True),
        sa.Column("cash_transaction_id", sa.String(length=36), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="ck_loan_payments_amount_positive_bounds"),
        sa.ForeignKeyConstraint(["installment_id"], ["loan_installments.id"], name="fk_loan_payments_installment_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_loan_payments_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["cash_transaction_id"], ["transactions.id"], name="fk_loan_payments_cash_transaction_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_loan_payments"),
        sa.UniqueConstraint("cash_transaction_id", name="uq_loan_payments_cash_transaction_id"),
    )
    op.create_index("ix_loan_payments_installment_id", "loan_payments", ["installment_id"])
    op.create_index("ix_loan_payments_account_id", "loan_payments", ["account_id"])
    op.create_index("ix_loan_payments_date", "loan_payments", ["date"])

    op.create_table(
        "loan_adjustments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("loan_id", sa.String(length=36), nullable=False),
        sa.Column("installment_id", sa.String(length=36), nullable=False),
        sa.Column("reduction_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("reduction_cents BETWEEN 1 AND 99999999999", name="ck_loan_adjustments_reduction_positive_bounds"),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"], name="fk_loan_adjustments_loan_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["installment_id"], ["loan_installments.id"], name="fk_loan_adjustments_installment_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_loan_adjustments"),
    )
    op.create_index("ix_loan_adjustments_loan_id", "loan_adjustments", ["loan_id"])
    op.create_index("ix_loan_adjustments_installment_id", "loan_adjustments", ["installment_id"])
    op.create_index("ix_loan_adjustments_date", "loan_adjustments", ["date"])

    op.create_table(
        "recurring_rules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("payment_method", sa.String(length=16), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("expected_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.String(length=36), nullable=False),
        sa.Column("detail", sa.String(length=255), nullable=True),
        sa.Column("account_id", sa.String(length=36), nullable=True),
        sa.Column("card_id", sa.String(length=36), nullable=True),
        sa.Column("frequency", sa.String(length=16), nullable=False),
        sa.Column("interval_value", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("expected_amount_cents BETWEEN 1 AND 99999999999", name="ck_recurring_rules_expected_amount_bounds"),
        sa.CheckConstraint("interval_value >= 1", name="ck_recurring_rules_interval_positive"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], name="fk_recurring_rules_category_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_recurring_rules_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["card_id"], ["credit_cards.id"], name="fk_recurring_rules_card_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_recurring_rules"),
    )
    op.create_index("ix_recurring_rules_category_id", "recurring_rules", ["category_id"])
    op.create_index("ix_recurring_rules_account_id", "recurring_rules", ["account_id"])
    op.create_index("ix_recurring_rules_card_id", "recurring_rules", ["card_id"])
    op.create_index("ix_recurring_rules_active", "recurring_rules", ["active"])

    op.create_table(
        "recurring_occurrences",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("rule_id", sa.String(length=36), nullable=False),
        sa.Column("planned_date", sa.Date(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("planned_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("realized_source_type", sa.String(length=32), nullable=True),
        sa.Column("realized_source_id", sa.String(length=36), nullable=True),
        sa.Column("override_description", sa.String(length=255), nullable=True),
        sa.Column("override_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("planned_amount_cents BETWEEN 1 AND 99999999999", name="ck_recurring_occurrences_planned_amount_bounds"),
        sa.ForeignKeyConstraint(["rule_id"], ["recurring_rules.id"], name="fk_recurring_occurrences_rule_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_recurring_occurrences"),
        sa.UniqueConstraint("rule_id", "planned_date", name="uq_recurring_occurrences_rule_planned_date"),
    )
    op.create_index("ix_recurring_occurrences_effective_date", "recurring_occurrences", ["effective_date"])
    op.create_index("ix_recurring_occurrences_status", "recurring_occurrences", ["status"])

    op.create_table(
        "budgets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("category_id", sa.String(length=36), nullable=False),
        sa.Column("year_month", sa.String(length=7), nullable=False),
        sa.Column("limit_cents", sa.BigInteger(), nullable=False),
        sa.Column("warning_threshold_percent", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("exceeded_threshold_percent", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("repeat_following_months", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("limit_cents BETWEEN 1 AND 99999999999", name="ck_budgets_limit_positive_bounds"),
        sa.CheckConstraint("warning_threshold_percent BETWEEN 1 AND 100", name="ck_budgets_warning_threshold_range"),
        sa.CheckConstraint("exceeded_threshold_percent >= warning_threshold_percent", name="ck_budgets_exceeded_ge_warning"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], name="fk_budgets_category_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_budgets"),
        sa.UniqueConstraint("category_id", "year_month", name="uq_budgets_category_year_month"),
    )
    op.create_index("ix_budgets_year_month", "budgets", ["year_month"])

    op.create_table(
        "goals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("target_cents", sa.BigInteger(), nullable=False),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("color_hex", sa.BigInteger(), nullable=False),
        sa.Column("icon_name", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("target_cents BETWEEN 1 AND 99999999999", name="ck_goals_target_positive_bounds"),
        sa.PrimaryKeyConstraint("id", name="pk_goals"),
    )
    op.create_index("ix_goals_state", "goals", ["state"])

    op.create_table(
        "goal_reservation_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("goal_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("signed_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("linked_transfer_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "signed_amount_cents BETWEEN -99999999999 AND 99999999999 AND signed_amount_cents <> 0",
            name="ck_goal_reservation_events_signed_amount_bounds",
        ),
        sa.ForeignKeyConstraint(["goal_id"], ["goals.id"], name="fk_goal_reservation_events_goal_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], name="fk_goal_reservation_events_account_id", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["linked_transfer_id"], ["transfers.id"], name="fk_goal_reservation_events_linked_transfer_id", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_goal_reservation_events"),
    )
    op.create_index("ix_goal_reservation_events_goal_id", "goal_reservation_events", ["goal_id"])
    op.create_index("ix_goal_reservation_events_account_id", "goal_reservation_events", ["account_id"])
    op.create_index("ix_goal_reservation_events_linked_transfer_id", "goal_reservation_events", ["linked_transfer_id"])
    op.create_index("ix_goal_reservation_events_date", "goal_reservation_events", ["date"])

    op.create_table(
        "reminder_preferences",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("days_before", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("preferred_hour", sa.Integer(), nullable=False, server_default="9"),
        sa.Column("preferred_minute", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("days_before BETWEEN 0 AND 60", name="ck_reminder_preferences_days_before_range"),
        sa.CheckConstraint("preferred_hour BETWEEN 0 AND 23", name="ck_reminder_preferences_preferred_hour_range"),
        sa.CheckConstraint("preferred_minute BETWEEN 0 AND 59", name="ck_reminder_preferences_preferred_minute_range"),
        sa.PrimaryKeyConstraint("id", name="pk_reminder_preferences"),
        sa.UniqueConstraint("type", name="uq_reminder_preferences_type"),
    )


def downgrade() -> None:
    op.drop_table("reminder_preferences")
    op.drop_table("goal_reservation_events")
    op.drop_table("goals")
    op.drop_table("budgets")
    op.drop_table("recurring_occurrences")
    op.drop_table("recurring_rules")
    op.drop_table("loan_adjustments")
    op.drop_table("loan_payments")
    op.drop_table("loan_installments")
    op.drop_table("loans")
    op.drop_table("credit_adjustments")
    op.drop_table("invoice_allocations")
    op.drop_table("invoice_payments")
    op.drop_table("credit_installments")
    op.drop_table("invoices")
    op.drop_table("credit_purchases")
    op.drop_table("transfers")
    op.drop_table("transactions")
    op.drop_table("credit_cards")
    op.drop_table("categories")
    op.drop_table("accounts")

    op.drop_table("reported_conflicts")
    op.drop_table("sync_commit_changes")
    op.drop_table("sync_commits")
    op.drop_table("sync_operations")
    op.drop_table("entity_revisions")
    op.drop_table("dataset_state")

    op.drop_table("pairing_codes")
    op.drop_table("devices")
    op.drop_table("web_sessions")
    op.drop_table("owner_accounts")

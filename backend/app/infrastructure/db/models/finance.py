from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base


class AccountRecord(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("ix_accounts_archived", "archived"),
        CheckConstraint("opening_balance_cents BETWEEN -99999999999 AND 99999999999", name="opening_balance_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    opening_balance_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    opening_date: Mapped[date] = mapped_column(Date, nullable=False)
    color_hex: Mapped[int] = mapped_column(BigInteger, nullable=False)
    icon_name: Mapped[str] = mapped_column(String(64), nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditCardRecord(Base):
    __tablename__ = "credit_cards"
    __table_args__ = (
        Index("ix_credit_cards_account_id", "account_id"),
        Index("ix_credit_cards_archived", "archived"),
        CheckConstraint("closing_day BETWEEN 1 AND 31", name="closing_day_range"),
        CheckConstraint("due_day BETWEEN 1 AND 31", name="due_day_range"),
        CheckConstraint("limit_cents IS NULL OR (limit_cents BETWEEN 1 AND 99999999999)", name="limit_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    limit_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    closing_day: Mapped[int] = mapped_column(Integer, nullable=False)
    due_day: Mapped[int] = mapped_column(Integer, nullable=False)
    color_hex: Mapped[int] = mapped_column(BigInteger, nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CategoryRecord(Base):
    __tablename__ = "categories"
    __table_args__ = (
        Index("ix_categories_type_archived", "type", "archived"),
        Index(
            "uq_categories_active_type_lower_name",
            "type",
            text("lower(trim(name))"),
            unique=True,
            postgresql_where=text("archived = false"),
            sqlite_where=text("archived = 0"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    color_hex: Mapped[int] = mapped_column(BigInteger, nullable=False)
    icon_name: Mapped[str] = mapped_column(String(64), nullable=False)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TransactionRecord(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_account_id", "account_id"),
        Index("ix_transactions_category_id", "category_id"),
        Index("ix_transactions_date", "date"),
        Index("ix_transactions_type", "type"),
        Index("ix_transactions_source", "source_type", "source_id"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    category_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=True
    )
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TransferRecord(Base):
    __tablename__ = "transfers"
    __table_args__ = (
        Index("ix_transfers_from_account_id", "from_account_id"),
        Index("ix_transfers_to_account_id", "to_account_id"),
        Index("ix_transfers_date", "date"),
        CheckConstraint("from_account_id <> to_account_id", name="distinct_accounts"),
        CheckConstraint("out_transaction_id <> in_transaction_id", name="distinct_transactions"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    from_account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    to_account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    out_transaction_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    in_transaction_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditPurchaseRecord(Base):
    __tablename__ = "credit_purchases"
    __table_args__ = (
        Index("ix_credit_purchases_card_id", "card_id"),
        Index("ix_credit_purchases_category_id", "category_id"),
        Index("ix_credit_purchases_date", "date"),
        CheckConstraint("total_cents BETWEEN 1 AND 99999999999", name="total_positive_bounds"),
        CheckConstraint("installment_count BETWEEN 1 AND 120", name="installment_count_range"),
        CheckConstraint("historical_paid_count >= 0 AND historical_paid_count <= installment_count", name="historical_paid_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    card_id: Mapped[str] = mapped_column(String(36), ForeignKey("credit_cards.id", ondelete="RESTRICT"), nullable=False)
    category_id: Mapped[str] = mapped_column(String(36), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    installment_count: Mapped[int] = mapped_column(Integer, nullable=False)
    first_cycle: Mapped[str] = mapped_column(String(7), nullable=False)
    historical_paid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvoiceRecord(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("card_id", "cycle", name="uq_invoices_card_cycle"),
        Index("ix_invoices_due_date", "due_date"),
        Index("ix_invoices_closing_date", "closing_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    card_id: Mapped[str] = mapped_column(String(36), ForeignKey("credit_cards.id", ondelete="RESTRICT"), nullable=False)
    cycle: Mapped[str] = mapped_column(String(7), nullable=False)
    closing_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditInstallmentRecord(Base):
    __tablename__ = "credit_installments"
    __table_args__ = (
        UniqueConstraint("purchase_id", "sequence", name="uq_credit_installments_purchase_seq"),
        Index("ix_credit_installments_invoice_id", "invoice_id"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
        CheckConstraint("historical_paid_cents >= 0 AND historical_paid_cents <= amount_cents", name="historical_paid_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    purchase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_purchases.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    historical_paid_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvoicePaymentRecord(Base):
    __tablename__ = "invoice_payments"
    __table_args__ = (
        Index("ix_invoice_payments_invoice_id", "invoice_id"),
        Index("ix_invoice_payments_account_id", "account_id"),
        Index("ix_invoice_payments_date", "date"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    cash_transaction_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class InvoiceAllocationRecord(Base):
    __tablename__ = "invoice_allocations"
    __table_args__ = (
        Index("ix_invoice_allocations_payment_id", "payment_id"),
        Index("ix_invoice_allocations_installment_id", "installment_id"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoice_payments.id", ondelete="RESTRICT"), nullable=False
    )
    installment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_installments.id", ondelete="RESTRICT"), nullable=False
    )
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditAdjustmentRecord(Base):
    __tablename__ = "credit_adjustments"
    __table_args__ = (
        Index("ix_credit_adjustments_purchase_id", "purchase_id"),
        Index("ix_credit_adjustments_invoice_id", "invoice_id"),
        Index("ix_credit_adjustments_installment_id", "installment_id"),
        Index("ix_credit_adjustments_anticipation_id", "anticipation_id"),
        Index("ix_credit_adjustments_date", "date"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
        CheckConstraint("kind IN ('REFUND', 'ANTICIPATION_DISCOUNT')", name="kind_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    purchase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_purchases.id", ondelete="RESTRICT"), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False)
    installment_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("credit_installments.id", ondelete="RESTRICT"), nullable=True
    )
    anticipation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("credit_installment_anticipations.id", ondelete="RESTRICT"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="REFUND", server_default="REFUND")
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditInstallmentAnticipationRecord(Base):
    __tablename__ = "credit_installment_anticipations"
    __table_args__ = (
        Index("ix_cc_anticipations_purchase_id", "purchase_id"),
        Index("ix_cc_anticipations_card_id", "card_id"),
        Index("ix_cc_anticipations_target_invoice_id", "target_invoice_id"),
        Index("ix_cc_anticipations_status", "status"),
        CheckConstraint("nominal_total_cents BETWEEN 1 AND 99999999999", name="nominal_positive_bounds"),
        CheckConstraint("discount_cents >= 0 AND discount_cents <= nominal_total_cents", name="discount_bounds"),
        CheckConstraint("net_total_cents >= 0 AND net_total_cents = nominal_total_cents - discount_cents", name="net_exact"),
        CheckConstraint("status IN ('ACTIVE', 'REVERSED')", name="status_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    purchase_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_purchases.id", ondelete="RESTRICT"), nullable=False
    )
    card_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_cards.id", ondelete="RESTRICT"), nullable=False
    )
    target_invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False
    )
    target_cycle: Mapped[str] = mapped_column(String(7), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    nominal_total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    net_total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", server_default="ACTIVE")
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CreditInstallmentAnticipationItemRecord(Base):
    __tablename__ = "credit_installment_anticipation_items"
    __table_args__ = (
        UniqueConstraint("anticipation_id", "installment_id", name="uq_cc_ant_items_ant_inst"),
        Index("ix_cc_ant_items_anticipation_id", "anticipation_id"),
        Index("ix_cc_ant_items_installment_id", "installment_id"),
        CheckConstraint("nominal_amount_cents BETWEEN 1 AND 99999999999", name="nominal_positive_bounds"),
        CheckConstraint(
            "discount_allocated_cents >= 0 AND discount_allocated_cents <= nominal_amount_cents",
            name="discount_bounds",
        ),
        CheckConstraint(
            "net_amount_cents >= 0 AND net_amount_cents = nominal_amount_cents - discount_allocated_cents",
            name="net_exact",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    anticipation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_installment_anticipations.id", ondelete="RESTRICT"), nullable=False
    )
    installment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("credit_installments.id", ondelete="RESTRICT"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    from_invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False
    )
    from_cycle: Mapped[str] = mapped_column(String(7), nullable=False)
    to_invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False
    )
    to_cycle: Mapped[str] = mapped_column(String(7), nullable=False)
    nominal_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_allocated_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    net_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanRecord(Base):
    __tablename__ = "loans"
    __table_args__ = (
        Index("ix_loans_received_account_id", "received_account_id"),
        Index("ix_loans_default_payer_account_id", "default_payer_account_id"),
        CheckConstraint("total_contracted_cents BETWEEN 1 AND 99999999999", name="total_positive_bounds"),
        CheckConstraint("principal_cents IS NULL OR (principal_cents BETWEEN 1 AND 99999999999)", name="principal_bounds"),
        CheckConstraint("installment_count >= 1", name="installment_count_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    lender: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    principal_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    total_contracted_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    interest_and_fees_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    received_account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    default_payer_account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    installment_count: Mapped[int] = mapped_column(Integer, nullable=False)
    historical_paid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_preexisting: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    disbursement_transaction_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanInstallmentRecord(Base):
    __tablename__ = "loan_installments"
    __table_args__ = (
        UniqueConstraint("loan_id", "sequence", name="uq_loan_installments_loan_seq"),
        Index("ix_loan_installments_due_date", "due_date"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
        CheckConstraint("historical_paid_cents >= 0 AND historical_paid_cents <= amount_cents", name="historical_paid_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    loan_id: Mapped[str] = mapped_column(String(36), ForeignKey("loans.id", ondelete="RESTRICT"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    historical_paid_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanPaymentRecord(Base):
    __tablename__ = "loan_payments"
    __table_args__ = (
        Index("ix_loan_payments_installment_id", "installment_id"),
        Index("ix_loan_payments_account_id", "account_id"),
        Index("ix_loan_payments_anticipation_id", "anticipation_id"),
        Index("ix_loan_payments_settlement_group_id", "settlement_group_id"),
        Index("ix_loan_payments_date", "date"),
        CheckConstraint("amount_cents BETWEEN 1 AND 99999999999", name="amount_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    installment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("loan_installments.id", ondelete="RESTRICT"), nullable=False
    )
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    anticipation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("loan_installment_anticipations.id", ondelete="RESTRICT"), nullable=True
    )
    settlement_group_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    cash_transaction_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanAdjustmentRecord(Base):
    __tablename__ = "loan_adjustments"
    __table_args__ = (
        Index("ix_loan_adjustments_loan_id", "loan_id"),
        Index("ix_loan_adjustments_installment_id", "installment_id"),
        Index("ix_loan_adjustments_anticipation_id", "anticipation_id"),
        Index("ix_loan_adjustments_settlement_group_id", "settlement_group_id"),
        Index("ix_loan_adjustments_date", "date"),
        CheckConstraint("reduction_cents BETWEEN 1 AND 99999999999", name="reduction_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    loan_id: Mapped[str] = mapped_column(String(36), ForeignKey("loans.id", ondelete="RESTRICT"), nullable=False)
    installment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("loan_installments.id", ondelete="RESTRICT"), nullable=False
    )
    anticipation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("loan_installment_anticipations.id", ondelete="RESTRICT"), nullable=True
    )
    settlement_group_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reduction_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanInstallmentAnticipationRecord(Base):
    __tablename__ = "loan_installment_anticipations"
    __table_args__ = (
        Index("ix_loan_anticipations_loan_id", "loan_id"),
        Index("ix_loan_anticipations_account_id", "account_id"),
        Index("ix_loan_anticipations_status", "status"),
        CheckConstraint("nominal_total_cents BETWEEN 1 AND 99999999999", name="nominal_positive_bounds"),
        CheckConstraint("actual_pay_cents BETWEEN 1 AND 99999999999", name="actual_pay_positive_bounds"),
        CheckConstraint("discount_cents >= 0 AND discount_cents = nominal_total_cents - actual_pay_cents", name="discount_exact"),
        CheckConstraint("status IN ('ACTIVE', 'REVERSED')", name="status_valid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    loan_id: Mapped[str] = mapped_column(String(36), ForeignKey("loans.id", ondelete="RESTRICT"), nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    time: Mapped[time | None] = mapped_column(Time, nullable=True)
    nominal_total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_pay_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", server_default="ACTIVE")
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LoanInstallmentAnticipationItemRecord(Base):
    __tablename__ = "loan_installment_anticipation_items"
    __table_args__ = (
        UniqueConstraint("anticipation_id", "installment_id", name="uq_loan_ant_items_ant_inst"),
        Index("ix_loan_ant_items_anticipation_id", "anticipation_id"),
        Index("ix_loan_ant_items_installment_id", "installment_id"),
        CheckConstraint("nominal_remaining_cents BETWEEN 1 AND 99999999999", name="nominal_positive_bounds"),
        CheckConstraint("paid_cents >= 0 AND discount_cents >= 0", name="non_negative_parts"),
        CheckConstraint("paid_cents + discount_cents = nominal_remaining_cents", name="parts_sum_exact"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    anticipation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("loan_installment_anticipations.id", ondelete="RESTRICT"), nullable=False
    )
    installment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("loan_installments.id", ondelete="RESTRICT"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    nominal_remaining_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    paid_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    cash_transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    adjustment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RecurringRuleRecord(Base):
    __tablename__ = "recurring_rules"
    __table_args__ = (
        Index("ix_recurring_rules_category_id", "category_id"),
        Index("ix_recurring_rules_account_id", "account_id"),
        Index("ix_recurring_rules_card_id", "card_id"),
        Index("ix_recurring_rules_active", "active"),
        CheckConstraint("expected_amount_cents BETWEEN 1 AND 99999999999", name="expected_amount_bounds"),
        CheckConstraint("interval_value >= 1", name="interval_positive"),
        CheckConstraint(
            "business_day_index IS NULL OR (business_day_index BETWEEN 1 AND 23)",
            name="business_day_index_range",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    expected_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    category_id: Mapped[str] = mapped_column(String(36), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=True
    )
    card_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("credit_cards.id", ondelete="RESTRICT"), nullable=True
    )
    frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    interval_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    schedule_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="FIXED_DAY", server_default="FIXED_DAY")
    business_day_adjustment: Mapped[str] = mapped_column(
        String(24), nullable=False, default="NONE", server_default="NONE"
    )
    business_day_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    holiday_calendar: Mapped[str] = mapped_column(
        String(24), nullable=False, default="BR_NATIONAL", server_default="BR_NATIONAL"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RecurringOccurrenceRecord(Base):
    __tablename__ = "recurring_occurrences"
    __table_args__ = (
        UniqueConstraint("rule_id", "planned_date", name="uq_recurring_occurrences_rule_planned_date"),
        Index("ix_recurring_occurrences_effective_date", "effective_date"),
        Index("ix_recurring_occurrences_status", "status"),
        CheckConstraint("planned_amount_cents BETWEEN 1 AND 99999999999", name="planned_amount_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    rule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("recurring_rules.id", ondelete="RESTRICT"), nullable=False
    )
    planned_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    planned_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    realized_source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    realized_source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    override_description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    override_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BudgetRecord(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("category_id", "year_month", name="uq_budgets_category_year_month"),
        Index("ix_budgets_year_month", "year_month"),
        CheckConstraint("limit_cents BETWEEN 1 AND 99999999999", name="limit_positive_bounds"),
        CheckConstraint("warning_threshold_percent BETWEEN 1 AND 100", name="warning_threshold_range"),
        CheckConstraint("exceeded_threshold_percent >= warning_threshold_percent", name="exceeded_ge_warning"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    category_id: Mapped[str] = mapped_column(String(36), ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    year_month: Mapped[str] = mapped_column(String(7), nullable=False)
    limit_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    warning_threshold_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    exceeded_threshold_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    repeat_following_months: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GoalRecord(Base):
    __tablename__ = "goals"
    __table_args__ = (
        Index("ix_goals_state", "state"),
        CheckConstraint("target_cents BETWEEN 1 AND 99999999999", name="target_positive_bounds"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    color_hex: Mapped[int] = mapped_column(BigInteger, nullable=False)
    icon_name: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GoalReservationEventRecord(Base):
    __tablename__ = "goal_reservation_events"
    __table_args__ = (
        Index("ix_goal_reservation_events_goal_id", "goal_id"),
        Index("ix_goal_reservation_events_account_id", "account_id"),
        Index("ix_goal_reservation_events_linked_transfer_id", "linked_transfer_id"),
        Index("ix_goal_reservation_events_date", "date"),
        CheckConstraint(
            "signed_amount_cents BETWEEN -99999999999 AND 99999999999 AND signed_amount_cents <> 0",
            name="signed_amount_bounds",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    goal_id: Mapped[str] = mapped_column(String(36), ForeignKey("goals.id", ondelete="RESTRICT"), nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False)
    signed_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    linked_transfer_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("transfers.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReminderPreferenceRecord(Base):
    __tablename__ = "reminder_preferences"
    __table_args__ = (
        CheckConstraint("days_before BETWEEN 0 AND 60", name="days_before_range"),
        CheckConstraint("preferred_hour BETWEEN 0 AND 23", name="preferred_hour_range"),
        CheckConstraint("preferred_minute BETWEEN 0 AND 59", name="preferred_minute_range"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    type: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    days_before: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    preferred_hour: Mapped[int] = mapped_column(Integer, nullable=False, default=9)
    preferred_minute: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

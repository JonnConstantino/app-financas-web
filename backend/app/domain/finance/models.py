from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time

from app.domain.dates import YearMonth
from app.domain.enums import (
    AccountType,
    AnticipationStatus,
    BusinessDayAdjustment,
    CashFlowDirection,
    CategoryType,
    CreditAdjustmentKind,
    GoalState,
    HolidayCalendar,
    OccurrenceStatus,
    RecurringFrequency,
    RecurringPaymentMethod,
    RecurringScheduleMode,
    ReminderType,
    TransactionType,
)


@dataclass(frozen=True)
class Account:
    id: str
    name: str
    type: AccountType
    opening_balance_cents: int
    opening_date: date
    color_hex: int
    icon_name: str
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CreditCard:
    id: str
    account_id: str
    name: str
    limit_cents: int | None
    closing_day: int
    due_day: int
    color_hex: int
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Category:
    id: str
    type: CategoryType
    name: str
    color_hex: int
    icon_name: str
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Transaction:
    id: str
    type: TransactionType
    direction: CashFlowDirection
    description: str
    amount_cents: int
    category_id: str | None
    detail: str | None
    date: date
    time: time | None
    note: str | None
    account_id: str
    source_type: str | None
    source_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Transfer:
    id: str
    from_account_id: str
    to_account_id: str
    amount_cents: int
    date: date
    time: time | None
    note: str | None
    out_transaction_id: str
    in_transaction_id: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CreditPurchase:
    id: str
    card_id: str
    category_id: str
    description: str
    detail: str | None
    total_cents: int
    date: date
    time: time | None
    installment_count: int
    first_cycle: YearMonth
    historical_paid_count: int
    note: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Invoice:
    id: str
    card_id: str
    cycle: YearMonth
    closing_date: date
    due_date: date
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CreditInstallment:
    id: str
    purchase_id: str
    invoice_id: str
    sequence: int
    amount_cents: int
    historical_paid_cents: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InvoicePayment:
    id: str
    invoice_id: str
    account_id: str
    amount_cents: int
    date: date
    time: time | None
    cash_transaction_id: str
    note: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InvoiceAllocation:
    id: str
    payment_id: str
    installment_id: str
    amount_cents: int
    created_at: datetime


@dataclass(frozen=True)
class CreditAdjustment:
    id: str
    purchase_id: str
    invoice_id: str
    amount_cents: int
    date: date
    reason: str
    created_at: datetime
    updated_at: datetime
    kind: CreditAdjustmentKind = CreditAdjustmentKind.REFUND
    installment_id: str | None = None
    anticipation_id: str | None = None


@dataclass(frozen=True)
class CreditInstallmentAnticipation:
    id: str
    purchase_id: str
    card_id: str
    target_invoice_id: str
    target_cycle: YearMonth
    date: date
    nominal_total_cents: int
    discount_cents: int
    net_total_cents: int
    note: str | None
    status: AnticipationStatus
    reversed_at: datetime | None
    reversal_reason: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class CreditInstallmentAnticipationItem:
    id: str
    anticipation_id: str
    installment_id: str
    sequence: int
    from_invoice_id: str
    from_cycle: YearMonth
    to_invoice_id: str
    to_cycle: YearMonth
    nominal_amount_cents: int
    discount_allocated_cents: int
    net_amount_cents: int
    created_at: datetime


@dataclass(frozen=True)
class Loan:
    id: str
    lender: str
    name: str
    principal_cents: int | None
    total_contracted_cents: int
    interest_and_fees_cents: int | None
    date: date
    time: time | None
    received_account_id: str | None
    default_payer_account_id: str | None
    installment_count: int
    historical_paid_count: int
    is_preexisting: bool
    note: str | None
    disbursement_transaction_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class LoanInstallment:
    id: str
    loan_id: str
    sequence: int
    due_date: date
    amount_cents: int
    historical_paid_cents: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class LoanPayment:
    id: str
    installment_id: str
    account_id: str
    amount_cents: int
    date: date
    time: time | None
    cash_transaction_id: str
    note: str | None
    created_at: datetime
    updated_at: datetime
    anticipation_id: str | None = None
    settlement_group_id: str | None = None


@dataclass(frozen=True)
class LoanAdjustment:
    id: str
    loan_id: str
    installment_id: str
    reduction_cents: int
    date: date
    reason: str
    created_at: datetime
    updated_at: datetime
    anticipation_id: str | None = None
    settlement_group_id: str | None = None


@dataclass(frozen=True)
class LoanInstallmentAnticipation:
    id: str
    loan_id: str
    account_id: str
    date: date
    time: time | None
    nominal_total_cents: int
    actual_pay_cents: int
    discount_cents: int
    note: str | None
    status: AnticipationStatus
    reversed_at: datetime | None
    reversal_reason: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class LoanInstallmentAnticipationItem:
    id: str
    anticipation_id: str
    installment_id: str
    sequence: int
    due_date: date
    nominal_remaining_cents: int
    paid_cents: int
    discount_cents: int
    payment_id: str | None
    cash_transaction_id: str | None
    adjustment_id: str | None
    created_at: datetime


@dataclass(frozen=True)
class RecurringRule:
    id: str
    type: CategoryType
    payment_method: RecurringPaymentMethod
    description: str
    expected_amount_cents: int
    category_id: str
    detail: str | None
    account_id: str | None
    card_id: str | None
    frequency: RecurringFrequency
    interval_value: int
    start_date: date
    end_date: date | None
    active: bool
    note: str | None
    created_at: datetime
    updated_at: datetime
    schedule_mode: RecurringScheduleMode = RecurringScheduleMode.FIXED_DAY
    business_day_adjustment: BusinessDayAdjustment = BusinessDayAdjustment.NONE
    business_day_index: int | None = None
    holiday_calendar: HolidayCalendar = HolidayCalendar.BR_NATIONAL


@dataclass(frozen=True)
class RecurringOccurrence:
    id: str
    rule_id: str
    planned_date: date
    effective_date: date
    planned_amount_cents: int
    status: OccurrenceStatus
    realized_source_type: str | None
    realized_source_id: str | None
    override_description: str | None
    override_note: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Budget:
    id: str
    category_id: str
    year_month: YearMonth
    limit_cents: int
    warning_threshold_percent: int
    exceeded_threshold_percent: int
    repeat_following_months: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Goal:
    id: str
    name: str
    target_cents: int
    deadline: date | None
    color_hex: int
    icon_name: str
    state: GoalState
    note: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class GoalReservationEvent:
    id: str
    goal_id: str
    account_id: str
    signed_amount_cents: int
    date: date
    note: str | None
    linked_transfer_id: str | None
    created_at: datetime


@dataclass(frozen=True)
class ReminderPreference:
    id: str
    type: ReminderType
    enabled: bool
    days_before: int
    preferred_hour: int
    preferred_minute: int
    updated_at: datetime


@dataclass(frozen=True)
class FinanceSnapshot:
    accounts: tuple[Account, ...] = field(default_factory=tuple)
    credit_cards: tuple[CreditCard, ...] = field(default_factory=tuple)
    categories: tuple[Category, ...] = field(default_factory=tuple)
    transactions: tuple[Transaction, ...] = field(default_factory=tuple)
    transfers: tuple[Transfer, ...] = field(default_factory=tuple)
    credit_purchases: tuple[CreditPurchase, ...] = field(default_factory=tuple)
    invoices: tuple[Invoice, ...] = field(default_factory=tuple)
    credit_installments: tuple[CreditInstallment, ...] = field(default_factory=tuple)
    invoice_payments: tuple[InvoicePayment, ...] = field(default_factory=tuple)
    invoice_allocations: tuple[InvoiceAllocation, ...] = field(default_factory=tuple)
    credit_adjustments: tuple[CreditAdjustment, ...] = field(default_factory=tuple)
    credit_installment_anticipations: tuple[CreditInstallmentAnticipation, ...] = field(default_factory=tuple)
    credit_installment_anticipation_items: tuple[CreditInstallmentAnticipationItem, ...] = field(default_factory=tuple)
    loans: tuple[Loan, ...] = field(default_factory=tuple)
    loan_installments: tuple[LoanInstallment, ...] = field(default_factory=tuple)
    loan_payments: tuple[LoanPayment, ...] = field(default_factory=tuple)
    loan_adjustments: tuple[LoanAdjustment, ...] = field(default_factory=tuple)
    loan_installment_anticipations: tuple[LoanInstallmentAnticipation, ...] = field(default_factory=tuple)
    loan_installment_anticipation_items: tuple[LoanInstallmentAnticipationItem, ...] = field(default_factory=tuple)
    recurring_rules: tuple[RecurringRule, ...] = field(default_factory=tuple)
    recurring_occurrences: tuple[RecurringOccurrence, ...] = field(default_factory=tuple)
    budgets: tuple[Budget, ...] = field(default_factory=tuple)
    goals: tuple[Goal, ...] = field(default_factory=tuple)
    goal_reservation_events: tuple[GoalReservationEvent, ...] = field(default_factory=tuple)
    reminder_preferences: tuple[ReminderPreference, ...] = field(default_factory=tuple)

from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import ensure_utc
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
from app.domain.finance.models import (
    Account,
    Budget,
    Category,
    CreditAdjustment,
    CreditCard,
    CreditInstallment,
    CreditInstallmentAnticipation,
    CreditInstallmentAnticipationItem,
    CreditPurchase,
    FinanceSnapshot,
    Goal,
    GoalReservationEvent,
    Invoice,
    InvoiceAllocation,
    InvoicePayment,
    Loan,
    LoanAdjustment,
    LoanInstallment,
    LoanInstallmentAnticipation,
    LoanInstallmentAnticipationItem,
    LoanPayment,
    RecurringOccurrence,
    RecurringRule,
    ReminderPreference,
    Transaction,
    Transfer,
)
from app.domain.money import parse_cents_string
from app.infrastructure.db.models.finance import (
    AccountRecord,
    BudgetRecord,
    CategoryRecord,
    CreditAdjustmentRecord,
    CreditCardRecord,
    CreditInstallmentAnticipationItemRecord,
    CreditInstallmentAnticipationRecord,
    CreditInstallmentRecord,
    CreditPurchaseRecord,
    GoalRecord,
    GoalReservationEventRecord,
    InvoiceAllocationRecord,
    InvoicePaymentRecord,
    InvoiceRecord,
    LoanAdjustmentRecord,
    LoanInstallmentAnticipationItemRecord,
    LoanInstallmentAnticipationRecord,
    LoanInstallmentRecord,
    LoanPaymentRecord,
    LoanRecord,
    RecurringOccurrenceRecord,
    RecurringRuleRecord,
    ReminderPreferenceRecord,
    TransactionRecord,
    TransferRecord,
)


def fmt_utc(dt: datetime) -> str:
    return ensure_utc(dt).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt_time(t: time | None) -> str | None:
    if t is None:
        return None
    if t.second == 0 and t.microsecond == 0:
        return t.strftime("%H:%M")
    return t.strftime("%H:%M:%S")


def parse_opt_time(value: str | None) -> time | None:
    if value is None or value == "":
        return None
    return time.fromisoformat(value)


def parse_opt_cents(value: Any, *, require_positive: bool = False) -> int | None:
    if value is None:
        return None
    return parse_cents_string(value, require_positive=require_positive)


# ==================== ORM -> Domain ====================


def load_consistent_snapshot(db: Session) -> FinanceSnapshot:
    return FinanceSnapshot(
        accounts=tuple(
            Account(
                id=r.id,
                name=r.name,
                type=AccountType(r.type),
                opening_balance_cents=r.opening_balance_cents,
                opening_date=r.opening_date,
                color_hex=r.color_hex,
                icon_name=r.icon_name,
                archived=r.archived,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(AccountRecord)).all()
        ),
        credit_cards=tuple(
            CreditCard(
                id=r.id,
                account_id=r.account_id,
                name=r.name,
                limit_cents=r.limit_cents,
                closing_day=r.closing_day,
                due_day=r.due_day,
                color_hex=r.color_hex,
                archived=r.archived,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(CreditCardRecord)).all()
        ),
        categories=tuple(
            Category(
                id=r.id,
                type=CategoryType(r.type),
                name=r.name,
                color_hex=r.color_hex,
                icon_name=r.icon_name,
                archived=r.archived,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(CategoryRecord)).all()
        ),
        transactions=tuple(
            Transaction(
                id=r.id,
                type=TransactionType(r.type),
                direction=CashFlowDirection(r.direction),
                description=r.description,
                amount_cents=r.amount_cents,
                category_id=r.category_id,
                detail=r.detail,
                date=r.date,
                time=r.time,
                note=r.note,
                account_id=r.account_id,
                source_type=r.source_type,
                source_id=r.source_id,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(TransactionRecord)).all()
        ),
        transfers=tuple(
            Transfer(
                id=r.id,
                from_account_id=r.from_account_id,
                to_account_id=r.to_account_id,
                amount_cents=r.amount_cents,
                date=r.date,
                time=r.time,
                note=r.note,
                out_transaction_id=r.out_transaction_id,
                in_transaction_id=r.in_transaction_id,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(TransferRecord)).all()
        ),
        credit_purchases=tuple(
            CreditPurchase(
                id=r.id,
                card_id=r.card_id,
                category_id=r.category_id,
                description=r.description,
                detail=r.detail,
                total_cents=r.total_cents,
                date=r.date,
                time=r.time,
                installment_count=r.installment_count,
                first_cycle=YearMonth.parse(r.first_cycle),
                historical_paid_count=r.historical_paid_count,
                note=r.note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(CreditPurchaseRecord)).all()
        ),
        invoices=tuple(
            Invoice(
                id=r.id,
                card_id=r.card_id,
                cycle=YearMonth.parse(r.cycle),
                closing_date=r.closing_date,
                due_date=r.due_date,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(InvoiceRecord)).all()
        ),
        credit_installments=tuple(
            CreditInstallment(
                id=r.id,
                purchase_id=r.purchase_id,
                invoice_id=r.invoice_id,
                sequence=r.sequence,
                amount_cents=r.amount_cents,
                historical_paid_cents=r.historical_paid_cents,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(CreditInstallmentRecord)).all()
        ),
        invoice_payments=tuple(
            InvoicePayment(
                id=r.id,
                invoice_id=r.invoice_id,
                account_id=r.account_id,
                amount_cents=r.amount_cents,
                date=r.date,
                time=r.time,
                cash_transaction_id=r.cash_transaction_id,
                note=r.note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(InvoicePaymentRecord)).all()
        ),
        invoice_allocations=tuple(
            InvoiceAllocation(
                id=r.id,
                payment_id=r.payment_id,
                installment_id=r.installment_id,
                amount_cents=r.amount_cents,
                created_at=ensure_utc(r.created_at),
            )
            for r in db.scalars(select(InvoiceAllocationRecord)).all()
        ),
        credit_adjustments=tuple(
            CreditAdjustment(
                id=r.id,
                purchase_id=r.purchase_id,
                invoice_id=r.invoice_id,
                amount_cents=r.amount_cents,
                date=r.date,
                reason=r.reason,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
                kind=CreditAdjustmentKind(r.kind or CreditAdjustmentKind.REFUND.value),
                installment_id=r.installment_id,
                anticipation_id=r.anticipation_id,
            )
            for r in db.scalars(select(CreditAdjustmentRecord)).all()
        ),
        credit_installment_anticipations=tuple(
            CreditInstallmentAnticipation(
                id=r.id,
                purchase_id=r.purchase_id,
                card_id=r.card_id,
                target_invoice_id=r.target_invoice_id,
                target_cycle=YearMonth.parse(r.target_cycle),
                date=r.date,
                nominal_total_cents=r.nominal_total_cents,
                discount_cents=r.discount_cents,
                net_total_cents=r.net_total_cents,
                note=r.note,
                status=AnticipationStatus(r.status),
                reversed_at=ensure_utc(r.reversed_at) if r.reversed_at else None,
                reversal_reason=r.reversal_reason,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(CreditInstallmentAnticipationRecord)).all()
        ),
        credit_installment_anticipation_items=tuple(
            CreditInstallmentAnticipationItem(
                id=r.id,
                anticipation_id=r.anticipation_id,
                installment_id=r.installment_id,
                sequence=r.sequence,
                from_invoice_id=r.from_invoice_id,
                from_cycle=YearMonth.parse(r.from_cycle),
                to_invoice_id=r.to_invoice_id,
                to_cycle=YearMonth.parse(r.to_cycle),
                nominal_amount_cents=r.nominal_amount_cents,
                discount_allocated_cents=r.discount_allocated_cents,
                net_amount_cents=r.net_amount_cents,
                created_at=ensure_utc(r.created_at),
            )
            for r in db.scalars(select(CreditInstallmentAnticipationItemRecord)).all()
        ),
        loans=tuple(
            Loan(
                id=r.id,
                lender=r.lender,
                name=r.name,
                principal_cents=r.principal_cents,
                total_contracted_cents=r.total_contracted_cents,
                interest_and_fees_cents=r.interest_and_fees_cents,
                date=r.date,
                time=r.time,
                received_account_id=r.received_account_id,
                default_payer_account_id=r.default_payer_account_id,
                installment_count=r.installment_count,
                historical_paid_count=r.historical_paid_count,
                is_preexisting=r.is_preexisting,
                note=r.note,
                disbursement_transaction_id=r.disbursement_transaction_id,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(LoanRecord)).all()
        ),
        loan_installments=tuple(
            LoanInstallment(
                id=r.id,
                loan_id=r.loan_id,
                sequence=r.sequence,
                due_date=r.due_date,
                amount_cents=r.amount_cents,
                historical_paid_cents=r.historical_paid_cents,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(LoanInstallmentRecord)).all()
        ),
        loan_payments=tuple(
            LoanPayment(
                id=r.id,
                installment_id=r.installment_id,
                account_id=r.account_id,
                amount_cents=r.amount_cents,
                date=r.date,
                time=r.time,
                cash_transaction_id=r.cash_transaction_id,
                note=r.note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
                anticipation_id=r.anticipation_id,
                settlement_group_id=r.settlement_group_id,
            )
            for r in db.scalars(select(LoanPaymentRecord)).all()
        ),
        loan_adjustments=tuple(
            LoanAdjustment(
                id=r.id,
                loan_id=r.loan_id,
                installment_id=r.installment_id,
                reduction_cents=r.reduction_cents,
                date=r.date,
                reason=r.reason,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
                anticipation_id=r.anticipation_id,
                settlement_group_id=r.settlement_group_id,
            )
            for r in db.scalars(select(LoanAdjustmentRecord)).all()
        ),
        loan_installment_anticipations=tuple(
            LoanInstallmentAnticipation(
                id=r.id,
                loan_id=r.loan_id,
                account_id=r.account_id,
                date=r.date,
                time=r.time,
                nominal_total_cents=r.nominal_total_cents,
                actual_pay_cents=r.actual_pay_cents,
                discount_cents=r.discount_cents,
                note=r.note,
                status=AnticipationStatus(r.status),
                reversed_at=ensure_utc(r.reversed_at) if r.reversed_at else None,
                reversal_reason=r.reversal_reason,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(LoanInstallmentAnticipationRecord)).all()
        ),
        loan_installment_anticipation_items=tuple(
            LoanInstallmentAnticipationItem(
                id=r.id,
                anticipation_id=r.anticipation_id,
                installment_id=r.installment_id,
                sequence=r.sequence,
                due_date=r.due_date,
                nominal_remaining_cents=r.nominal_remaining_cents,
                paid_cents=r.paid_cents,
                discount_cents=r.discount_cents,
                payment_id=r.payment_id,
                cash_transaction_id=r.cash_transaction_id,
                adjustment_id=r.adjustment_id,
                created_at=ensure_utc(r.created_at),
            )
            for r in db.scalars(select(LoanInstallmentAnticipationItemRecord)).all()
        ),
        recurring_rules=tuple(
            RecurringRule(
                id=r.id,
                type=CategoryType(r.type),
                payment_method=RecurringPaymentMethod(r.payment_method),
                description=r.description,
                expected_amount_cents=r.expected_amount_cents,
                category_id=r.category_id,
                detail=r.detail,
                account_id=r.account_id,
                card_id=r.card_id,
                frequency=RecurringFrequency(r.frequency),
                interval_value=r.interval_value,
                start_date=r.start_date,
                end_date=r.end_date,
                active=r.active,
                note=r.note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
                schedule_mode=RecurringScheduleMode(r.schedule_mode or RecurringScheduleMode.FIXED_DAY.value),
                business_day_adjustment=BusinessDayAdjustment(
                    r.business_day_adjustment or BusinessDayAdjustment.NONE.value
                ),
                business_day_index=r.business_day_index,
                holiday_calendar=HolidayCalendar(r.holiday_calendar or HolidayCalendar.BR_NATIONAL.value),
            )
            for r in db.scalars(select(RecurringRuleRecord)).all()
        ),
        recurring_occurrences=tuple(
            RecurringOccurrence(
                id=r.id,
                rule_id=r.rule_id,
                planned_date=r.planned_date,
                effective_date=r.effective_date,
                planned_amount_cents=r.planned_amount_cents,
                status=OccurrenceStatus(r.status),
                realized_source_type=r.realized_source_type,
                realized_source_id=r.realized_source_id,
                override_description=r.override_description,
                override_note=r.override_note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(RecurringOccurrenceRecord)).all()
        ),
        budgets=tuple(
            Budget(
                id=r.id,
                category_id=r.category_id,
                year_month=YearMonth.parse(r.year_month),
                limit_cents=r.limit_cents,
                warning_threshold_percent=r.warning_threshold_percent,
                exceeded_threshold_percent=r.exceeded_threshold_percent,
                repeat_following_months=r.repeat_following_months,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(BudgetRecord)).all()
        ),
        goals=tuple(
            Goal(
                id=r.id,
                name=r.name,
                target_cents=r.target_cents,
                deadline=r.deadline,
                color_hex=r.color_hex,
                icon_name=r.icon_name,
                state=GoalState(r.state),
                note=r.note,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(GoalRecord)).all()
        ),
        goal_reservation_events=tuple(
            GoalReservationEvent(
                id=r.id,
                goal_id=r.goal_id,
                account_id=r.account_id,
                signed_amount_cents=r.signed_amount_cents,
                date=r.date,
                note=r.note,
                linked_transfer_id=r.linked_transfer_id,
                created_at=ensure_utc(r.created_at),
            )
            for r in db.scalars(select(GoalReservationEventRecord)).all()
        ),
        reminder_preferences=tuple(
            ReminderPreference(
                id=r.id,
                type=ReminderType(r.type),
                enabled=r.enabled,
                days_before=r.days_before,
                preferred_hour=r.preferred_hour,
                preferred_minute=r.preferred_minute,
                updated_at=ensure_utc(r.updated_at),
            )
            for r in db.scalars(select(ReminderPreferenceRecord)).all()
        ),
    )


# ==================== ORM -> Sync V1 Canonical JSON (money as decimal int strings, RFC3339 UTC) ====================


def serialize_entity(entity_type: str, rec: Any) -> dict[str, Any]:
    if entity_type == "account":
        return {
            "id": rec.id,
            "name": rec.name,
            "type": rec.type,
            "openingBalanceCents": str(rec.opening_balance_cents),
            "openingDate": rec.opening_date.isoformat(),
            "colorHex": rec.color_hex,
            "iconName": rec.icon_name,
            "archived": rec.archived,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "credit_card":
        return {
            "id": rec.id,
            "accountId": rec.account_id,
            "name": rec.name,
            "limitCents": str(rec.limit_cents) if rec.limit_cents is not None else None,
            "closingDay": rec.closing_day,
            "dueDay": rec.due_day,
            "colorHex": rec.color_hex,
            "archived": rec.archived,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "category":
        return {
            "id": rec.id,
            "type": rec.type,
            "name": rec.name,
            "colorHex": rec.color_hex,
            "iconName": rec.icon_name,
            "archived": rec.archived,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "transaction":
        return {
            "id": rec.id,
            "type": rec.type,
            "direction": rec.direction,
            "description": rec.description,
            "amountCents": str(rec.amount_cents),
            "categoryId": rec.category_id,
            "detail": rec.detail,
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "note": rec.note,
            "accountId": rec.account_id,
            "sourceType": rec.source_type,
            "sourceId": rec.source_id,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "transfer":
        return {
            "id": rec.id,
            "fromAccountId": rec.from_account_id,
            "toAccountId": rec.to_account_id,
            "amountCents": str(rec.amount_cents),
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "note": rec.note,
            "outTransactionId": rec.out_transaction_id,
            "inTransactionId": rec.in_transaction_id,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "credit_purchase":
        return {
            "id": rec.id,
            "cardId": rec.card_id,
            "categoryId": rec.category_id,
            "description": rec.description,
            "detail": rec.detail,
            "totalCents": str(rec.total_cents),
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "installmentCount": rec.installment_count,
            "firstCycle": rec.first_cycle,
            "historicalPaidCount": rec.historical_paid_count,
            "note": rec.note,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "invoice":
        return {
            "id": rec.id,
            "cardId": rec.card_id,
            "cycle": rec.cycle,
            "closingDate": rec.closing_date.isoformat(),
            "dueDate": rec.due_date.isoformat(),
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "credit_installment":
        return {
            "id": rec.id,
            "purchaseId": rec.purchase_id,
            "invoiceId": rec.invoice_id,
            "sequence": rec.sequence,
            "amountCents": str(rec.amount_cents),
            "historicalPaidCents": str(rec.historical_paid_cents),
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "invoice_payment":
        return {
            "id": rec.id,
            "invoiceId": rec.invoice_id,
            "accountId": rec.account_id,
            "amountCents": str(rec.amount_cents),
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "cashTransactionId": rec.cash_transaction_id,
            "note": rec.note,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "invoice_allocation":
        return {
            "id": rec.id,
            "paymentId": rec.payment_id,
            "installmentId": rec.installment_id,
            "amountCents": str(rec.amount_cents),
            "createdAt": fmt_utc(rec.created_at),
        }
    if entity_type == "credit_adjustment":
        return {
            "id": rec.id,
            "purchaseId": rec.purchase_id,
            "invoiceId": rec.invoice_id,
            "installmentId": rec.installment_id,
            "anticipationId": rec.anticipation_id,
            "kind": rec.kind or CreditAdjustmentKind.REFUND.value,
            "amountCents": str(rec.amount_cents),
            "date": rec.date.isoformat(),
            "reason": rec.reason,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "credit_installment_anticipation":
        return {
            "id": rec.id,
            "purchaseId": rec.purchase_id,
            "cardId": rec.card_id,
            "targetInvoiceId": rec.target_invoice_id,
            "targetCycle": rec.target_cycle,
            "date": rec.date.isoformat(),
            "nominalTotalCents": str(rec.nominal_total_cents),
            "discountCents": str(rec.discount_cents),
            "netTotalCents": str(rec.net_total_cents),
            "note": rec.note,
            "status": rec.status,
            "reversedAt": fmt_utc(rec.reversed_at) if rec.reversed_at else None,
            "reversalReason": rec.reversal_reason,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "credit_installment_anticipation_item":
        return {
            "id": rec.id,
            "anticipationId": rec.anticipation_id,
            "installmentId": rec.installment_id,
            "sequence": rec.sequence,
            "fromInvoiceId": rec.from_invoice_id,
            "fromCycle": rec.from_cycle,
            "toInvoiceId": rec.to_invoice_id,
            "toCycle": rec.to_cycle,
            "nominalAmountCents": str(rec.nominal_amount_cents),
            "discountAllocatedCents": str(rec.discount_allocated_cents),
            "netAmountCents": str(rec.net_amount_cents),
            "createdAt": fmt_utc(rec.created_at),
        }
    if entity_type == "loan":
        return {
            "id": rec.id,
            "lender": rec.lender,
            "name": rec.name,
            "principalCents": str(rec.principal_cents) if rec.principal_cents is not None else None,
            "totalContractedCents": str(rec.total_contracted_cents),
            "interestAndFeesCents": str(rec.interest_and_fees_cents) if rec.interest_and_fees_cents is not None else None,
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "receivedAccountId": rec.received_account_id,
            "defaultPayerAccountId": rec.default_payer_account_id,
            "installmentCount": rec.installment_count,
            "historicalPaidCount": rec.historical_paid_count,
            "isPreexisting": rec.is_preexisting,
            "note": rec.note,
            "disbursementTransactionId": rec.disbursement_transaction_id,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "loan_installment":
        return {
            "id": rec.id,
            "loanId": rec.loan_id,
            "sequence": rec.sequence,
            "dueDate": rec.due_date.isoformat(),
            "amountCents": str(rec.amount_cents),
            "historicalPaidCents": str(rec.historical_paid_cents),
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "loan_payment":
        return {
            "id": rec.id,
            "installmentId": rec.installment_id,
            "accountId": rec.account_id,
            "anticipationId": rec.anticipation_id,
            "settlementGroupId": rec.settlement_group_id,
            "amountCents": str(rec.amount_cents),
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "cashTransactionId": rec.cash_transaction_id,
            "note": rec.note,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "loan_adjustment":
        return {
            "id": rec.id,
            "loanId": rec.loan_id,
            "installmentId": rec.installment_id,
            "anticipationId": rec.anticipation_id,
            "settlementGroupId": rec.settlement_group_id,
            "reductionCents": str(rec.reduction_cents),
            "date": rec.date.isoformat(),
            "reason": rec.reason,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "loan_installment_anticipation":
        return {
            "id": rec.id,
            "loanId": rec.loan_id,
            "accountId": rec.account_id,
            "date": rec.date.isoformat(),
            "time": fmt_time(rec.time),
            "nominalTotalCents": str(rec.nominal_total_cents),
            "actualPayCents": str(rec.actual_pay_cents),
            "discountCents": str(rec.discount_cents),
            "note": rec.note,
            "status": rec.status,
            "reversedAt": fmt_utc(rec.reversed_at) if rec.reversed_at else None,
            "reversalReason": rec.reversal_reason,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "loan_installment_anticipation_item":
        return {
            "id": rec.id,
            "anticipationId": rec.anticipation_id,
            "installmentId": rec.installment_id,
            "sequence": rec.sequence,
            "dueDate": rec.due_date.isoformat(),
            "nominalRemainingCents": str(rec.nominal_remaining_cents),
            "paidCents": str(rec.paid_cents),
            "discountCents": str(rec.discount_cents),
            "paymentId": rec.payment_id,
            "cashTransactionId": rec.cash_transaction_id,
            "adjustmentId": rec.adjustment_id,
            "createdAt": fmt_utc(rec.created_at),
        }
    if entity_type == "recurring_rule":
        return {
            "id": rec.id,
            "type": rec.type,
            "paymentMethod": rec.payment_method,
            "description": rec.description,
            "expectedAmountCents": str(rec.expected_amount_cents),
            "categoryId": rec.category_id,
            "detail": rec.detail,
            "accountId": rec.account_id,
            "cardId": rec.card_id,
            "frequency": rec.frequency,
            "intervalValue": rec.interval_value,
            "startDate": rec.start_date.isoformat(),
            "endDate": rec.end_date.isoformat() if rec.end_date else None,
            "active": rec.active,
            "note": rec.note,
            "scheduleMode": rec.schedule_mode or RecurringScheduleMode.FIXED_DAY.value,
            "businessDayAdjustment": rec.business_day_adjustment or BusinessDayAdjustment.NONE.value,
            "businessDayIndex": rec.business_day_index,
            "holidayCalendar": rec.holiday_calendar or HolidayCalendar.BR_NATIONAL.value,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "recurring_occurrence":
        return {
            "id": rec.id,
            "ruleId": rec.rule_id,
            "plannedDate": rec.planned_date.isoformat(),
            "effectiveDate": rec.effective_date.isoformat(),
            "plannedAmountCents": str(rec.planned_amount_cents),
            "status": rec.status,
            "realizedSourceType": rec.realized_source_type,
            "realizedSourceId": rec.realized_source_id,
            "overrideDescription": rec.override_description,
            "overrideNote": rec.override_note,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "budget":
        return {
            "id": rec.id,
            "categoryId": rec.category_id,
            "yearMonth": rec.year_month,
            "limitCents": str(rec.limit_cents),
            "warningThresholdPercent": rec.warning_threshold_percent,
            "exceededThresholdPercent": rec.exceeded_threshold_percent,
            "repeatFollowingMonths": rec.repeat_following_months,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "goal":
        return {
            "id": rec.id,
            "name": rec.name,
            "targetCents": str(rec.target_cents),
            "deadline": rec.deadline.isoformat() if rec.deadline else None,
            "colorHex": rec.color_hex,
            "iconName": rec.icon_name,
            "state": rec.state,
            "note": rec.note,
            "createdAt": fmt_utc(rec.created_at),
            "updatedAt": fmt_utc(rec.updated_at),
        }
    if entity_type == "goal_reservation_event":
        return {
            "id": rec.id,
            "goalId": rec.goal_id,
            "accountId": rec.account_id,
            "signedAmountCents": str(rec.signed_amount_cents),
            "date": rec.date.isoformat(),
            "note": rec.note,
            "linkedTransferId": rec.linked_transfer_id,
            "createdAt": fmt_utc(rec.created_at),
        }
    if entity_type == "reminder_preference":
        return {
            "id": rec.id,
            "type": rec.type,
            "enabled": rec.enabled,
            "daysBefore": rec.days_before,
            "preferredHour": rec.preferred_hour,
            "preferredMinute": rec.preferred_minute,
            "updatedAt": fmt_utc(rec.updated_at),
        }
    raise ValueError(f"Tipo de entidade desconhecido: {entity_type}")


ENTITY_MODEL_MAP: dict[str, type[Any]] = {
    "account": AccountRecord,
    "credit_card": CreditCardRecord,
    "category": CategoryRecord,
    "transaction": TransactionRecord,
    "transfer": TransferRecord,
    "credit_purchase": CreditPurchaseRecord,
    "invoice": InvoiceRecord,
    "credit_installment": CreditInstallmentRecord,
    "invoice_payment": InvoicePaymentRecord,
    "invoice_allocation": InvoiceAllocationRecord,
    "credit_adjustment": CreditAdjustmentRecord,
    "credit_installment_anticipation": CreditInstallmentAnticipationRecord,
    "credit_installment_anticipation_item": CreditInstallmentAnticipationItemRecord,
    "loan": LoanRecord,
    "loan_installment": LoanInstallmentRecord,
    "loan_payment": LoanPaymentRecord,
    "loan_adjustment": LoanAdjustmentRecord,
    "loan_installment_anticipation": LoanInstallmentAnticipationRecord,
    "loan_installment_anticipation_item": LoanInstallmentAnticipationItemRecord,
    "recurring_rule": RecurringRuleRecord,
    "recurring_occurrence": RecurringOccurrenceRecord,
    "budget": BudgetRecord,
    "goal": GoalRecord,
    "goal_reservation_event": GoalReservationEventRecord,
    "reminder_preference": ReminderPreferenceRecord,
}


def serialize_db_snapshot_for_sync(db: Session) -> dict[str, list[dict[str, Any]]]:
    return {
        "accounts": [serialize_entity("account", r) for r in db.scalars(select(AccountRecord).order_by(AccountRecord.id)).all()],
        "creditCards": [serialize_entity("credit_card", r) for r in db.scalars(select(CreditCardRecord).order_by(CreditCardRecord.id)).all()],
        "categories": [serialize_entity("category", r) for r in db.scalars(select(CategoryRecord).order_by(CategoryRecord.id)).all()],
        "transactions": [serialize_entity("transaction", r) for r in db.scalars(select(TransactionRecord).order_by(TransactionRecord.id)).all()],
        "transfers": [serialize_entity("transfer", r) for r in db.scalars(select(TransferRecord).order_by(TransferRecord.id)).all()],
        "creditPurchases": [serialize_entity("credit_purchase", r) for r in db.scalars(select(CreditPurchaseRecord).order_by(CreditPurchaseRecord.id)).all()],
        "invoices": [serialize_entity("invoice", r) for r in db.scalars(select(InvoiceRecord).order_by(InvoiceRecord.id)).all()],
        "creditInstallments": [serialize_entity("credit_installment", r) for r in db.scalars(select(CreditInstallmentRecord).order_by(CreditInstallmentRecord.id)).all()],
        "invoicePayments": [serialize_entity("invoice_payment", r) for r in db.scalars(select(InvoicePaymentRecord).order_by(InvoicePaymentRecord.id)).all()],
        "invoiceAllocations": [serialize_entity("invoice_allocation", r) for r in db.scalars(select(InvoiceAllocationRecord).order_by(InvoiceAllocationRecord.id)).all()],
        "creditAdjustments": [serialize_entity("credit_adjustment", r) for r in db.scalars(select(CreditAdjustmentRecord).order_by(CreditAdjustmentRecord.id)).all()],
        "creditInstallmentAnticipations": [serialize_entity("credit_installment_anticipation", r) for r in db.scalars(select(CreditInstallmentAnticipationRecord).order_by(CreditInstallmentAnticipationRecord.id)).all()],
        "creditInstallmentAnticipationItems": [serialize_entity("credit_installment_anticipation_item", r) for r in db.scalars(select(CreditInstallmentAnticipationItemRecord).order_by(CreditInstallmentAnticipationItemRecord.id)).all()],
        "loans": [serialize_entity("loan", r) for r in db.scalars(select(LoanRecord).order_by(LoanRecord.id)).all()],
        "loanInstallments": [serialize_entity("loan_installment", r) for r in db.scalars(select(LoanInstallmentRecord).order_by(LoanInstallmentRecord.id)).all()],
        "loanPayments": [serialize_entity("loan_payment", r) for r in db.scalars(select(LoanPaymentRecord).order_by(LoanPaymentRecord.id)).all()],
        "loanAdjustments": [serialize_entity("loan_adjustment", r) for r in db.scalars(select(LoanAdjustmentRecord).order_by(LoanAdjustmentRecord.id)).all()],
        "loanInstallmentAnticipations": [serialize_entity("loan_installment_anticipation", r) for r in db.scalars(select(LoanInstallmentAnticipationRecord).order_by(LoanInstallmentAnticipationRecord.id)).all()],
        "loanInstallmentAnticipationItems": [serialize_entity("loan_installment_anticipation_item", r) for r in db.scalars(select(LoanInstallmentAnticipationItemRecord).order_by(LoanInstallmentAnticipationItemRecord.id)).all()],
        "recurringRules": [serialize_entity("recurring_rule", r) for r in db.scalars(select(RecurringRuleRecord).order_by(RecurringRuleRecord.id)).all()],
        "recurringOccurrences": [serialize_entity("recurring_occurrence", r) for r in db.scalars(select(RecurringOccurrenceRecord).order_by(RecurringOccurrenceRecord.id)).all()],
        "budgets": [serialize_entity("budget", r) for r in db.scalars(select(BudgetRecord).order_by(BudgetRecord.id)).all()],
        "goals": [serialize_entity("goal", r) for r in db.scalars(select(GoalRecord).order_by(GoalRecord.id)).all()],
        "goalReservationEvents": [serialize_entity("goal_reservation_event", r) for r in db.scalars(select(GoalReservationEventRecord).order_by(GoalReservationEventRecord.id)).all()],
        "reminderPreferences": [serialize_entity("reminder_preference", r) for r in db.scalars(select(ReminderPreferenceRecord).order_by(ReminderPreferenceRecord.id)).all()],
    }


def sync_snapshot_dict_to_domain(payload: dict[str, Any]) -> FinanceSnapshot:
    """Strictly parses Sync V1 snapshot JSON (money MUST be integer decimal strings, timestamps RFC3339 UTC)."""
    return FinanceSnapshot(
        accounts=tuple(
            Account(
                id=x["id"],
                name=x["name"],
                type=AccountType(x["type"]),
                opening_balance_cents=parse_cents_string(x["openingBalanceCents"]),
                opening_date=date.fromisoformat(x["openingDate"]),
                color_hex=int(x["colorHex"]),
                icon_name=x["iconName"],
                archived=bool(x["archived"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("accounts", [])
        ),
        credit_cards=tuple(
            CreditCard(
                id=x["id"],
                account_id=x["accountId"],
                name=x["name"],
                limit_cents=parse_opt_cents(x.get("limitCents"), require_positive=True),
                closing_day=int(x["closingDay"]),
                due_day=int(x["dueDay"]),
                color_hex=int(x["colorHex"]),
                archived=bool(x["archived"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("creditCards", [])
        ),
        categories=tuple(
            Category(
                id=x["id"],
                type=CategoryType(x["type"]),
                name=x["name"],
                color_hex=int(x["colorHex"]),
                icon_name=x["iconName"],
                archived=bool(x["archived"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("categories", [])
        ),
        transactions=tuple(
            Transaction(
                id=x["id"],
                type=TransactionType(x["type"]),
                direction=CashFlowDirection(x["direction"]),
                description=x["description"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                category_id=x.get("categoryId"),
                detail=x.get("detail"),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                note=x.get("note"),
                account_id=x["accountId"],
                source_type=x.get("sourceType"),
                source_id=x.get("sourceId"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("transactions", [])
        ),
        transfers=tuple(
            Transfer(
                id=x["id"],
                from_account_id=x["fromAccountId"],
                to_account_id=x["toAccountId"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                note=x.get("note"),
                out_transaction_id=x["outTransactionId"],
                in_transaction_id=x["inTransactionId"],
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("transfers", [])
        ),
        credit_purchases=tuple(
            CreditPurchase(
                id=x["id"],
                card_id=x["cardId"],
                category_id=x["categoryId"],
                description=x["description"],
                detail=x.get("detail"),
                total_cents=parse_cents_string(x["totalCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                installment_count=int(x["installmentCount"]),
                first_cycle=YearMonth.parse(x["firstCycle"]),
                historical_paid_count=int(x["historicalPaidCount"]),
                note=x.get("note"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("creditPurchases", [])
        ),
        invoices=tuple(
            Invoice(
                id=x["id"],
                card_id=x["cardId"],
                cycle=YearMonth.parse(x["cycle"]),
                closing_date=date.fromisoformat(x["closingDate"]),
                due_date=date.fromisoformat(x["dueDate"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("invoices", [])
        ),
        credit_installments=tuple(
            CreditInstallment(
                id=x["id"],
                purchase_id=x["purchaseId"],
                invoice_id=x["invoiceId"],
                sequence=int(x["sequence"]),
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                historical_paid_cents=parse_cents_string(x["historicalPaidCents"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("creditInstallments", [])
        ),
        invoice_payments=tuple(
            InvoicePayment(
                id=x["id"],
                invoice_id=x["invoiceId"],
                account_id=x["accountId"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                cash_transaction_id=x["cashTransactionId"],
                note=x.get("note"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("invoicePayments", [])
        ),
        invoice_allocations=tuple(
            InvoiceAllocation(
                id=x["id"],
                payment_id=x["paymentId"],
                installment_id=x["installmentId"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                created_at=parse_utc(x["createdAt"]),
            )
            for x in payload.get("invoiceAllocations", [])
        ),
        credit_adjustments=tuple(
            CreditAdjustment(
                id=x["id"],
                purchase_id=x["purchaseId"],
                invoice_id=x["invoiceId"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                reason=x["reason"],
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
                kind=CreditAdjustmentKind(x.get("kind") or CreditAdjustmentKind.REFUND.value),
                installment_id=x.get("installmentId"),
                anticipation_id=x.get("anticipationId"),
            )
            for x in payload.get("creditAdjustments", [])
        ),
        credit_installment_anticipations=tuple(
            CreditInstallmentAnticipation(
                id=x["id"],
                purchase_id=x["purchaseId"],
                card_id=x["cardId"],
                target_invoice_id=x["targetInvoiceId"],
                target_cycle=YearMonth.parse(x["targetCycle"]),
                date=date.fromisoformat(x["date"]),
                nominal_total_cents=parse_cents_string(x["nominalTotalCents"], require_positive=True),
                discount_cents=parse_cents_string(x["discountCents"]),
                net_total_cents=parse_cents_string(x["netTotalCents"]),
                note=x.get("note"),
                status=AnticipationStatus(x["status"]),
                reversed_at=parse_utc(x["reversedAt"]) if x.get("reversedAt") else None,
                reversal_reason=x.get("reversalReason"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("creditInstallmentAnticipations", [])
        ),
        credit_installment_anticipation_items=tuple(
            CreditInstallmentAnticipationItem(
                id=x["id"],
                anticipation_id=x["anticipationId"],
                installment_id=x["installmentId"],
                sequence=int(x["sequence"]),
                from_invoice_id=x["fromInvoiceId"],
                from_cycle=YearMonth.parse(x["fromCycle"]),
                to_invoice_id=x["toInvoiceId"],
                to_cycle=YearMonth.parse(x["toCycle"]),
                nominal_amount_cents=parse_cents_string(x["nominalAmountCents"], require_positive=True),
                discount_allocated_cents=parse_cents_string(x["discountAllocatedCents"]),
                net_amount_cents=parse_cents_string(x["netAmountCents"]),
                created_at=parse_utc(x["createdAt"]),
            )
            for x in payload.get("creditInstallmentAnticipationItems", [])
        ),
        loans=tuple(
            Loan(
                id=x["id"],
                lender=x["lender"],
                name=x["name"],
                principal_cents=parse_opt_cents(x.get("principalCents"), require_positive=True),
                total_contracted_cents=parse_cents_string(x["totalContractedCents"], require_positive=True),
                interest_and_fees_cents=parse_opt_cents(x.get("interestAndFeesCents")),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                received_account_id=x.get("receivedAccountId"),
                default_payer_account_id=x.get("defaultPayerAccountId"),
                installment_count=int(x["installmentCount"]),
                historical_paid_count=int(x["historicalPaidCount"]),
                is_preexisting=bool(x["isPreexisting"]),
                note=x.get("note"),
                disbursement_transaction_id=x.get("disbursementTransactionId"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("loans", [])
        ),
        loan_installments=tuple(
            LoanInstallment(
                id=x["id"],
                loan_id=x["loanId"],
                sequence=int(x["sequence"]),
                due_date=date.fromisoformat(x["dueDate"]),
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                historical_paid_cents=parse_cents_string(x["historicalPaidCents"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("loanInstallments", [])
        ),
        loan_payments=tuple(
            LoanPayment(
                id=x["id"],
                installment_id=x["installmentId"],
                account_id=x["accountId"],
                amount_cents=parse_cents_string(x["amountCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                cash_transaction_id=x["cashTransactionId"],
                note=x.get("note"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
                anticipation_id=x.get("anticipationId"),
                settlement_group_id=x.get("settlementGroupId"),
            )
            for x in payload.get("loanPayments", [])
        ),
        loan_adjustments=tuple(
            LoanAdjustment(
                id=x["id"],
                loan_id=x["loanId"],
                installment_id=x["installmentId"],
                reduction_cents=parse_cents_string(x["reductionCents"], require_positive=True),
                date=date.fromisoformat(x["date"]),
                reason=x["reason"],
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
                anticipation_id=x.get("anticipationId"),
                settlement_group_id=x.get("settlementGroupId"),
            )
            for x in payload.get("loanAdjustments", [])
        ),
        loan_installment_anticipations=tuple(
            LoanInstallmentAnticipation(
                id=x["id"],
                loan_id=x["loanId"],
                account_id=x["accountId"],
                date=date.fromisoformat(x["date"]),
                time=parse_opt_time(x.get("time")),
                nominal_total_cents=parse_cents_string(x["nominalTotalCents"], require_positive=True),
                actual_pay_cents=parse_cents_string(x["actualPayCents"], require_positive=True),
                discount_cents=parse_cents_string(x["discountCents"]),
                note=x.get("note"),
                status=AnticipationStatus(x["status"]),
                reversed_at=parse_utc(x["reversedAt"]) if x.get("reversedAt") else None,
                reversal_reason=x.get("reversalReason"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("loanInstallmentAnticipations", [])
        ),
        loan_installment_anticipation_items=tuple(
            LoanInstallmentAnticipationItem(
                id=x["id"],
                anticipation_id=x["anticipationId"],
                installment_id=x["installmentId"],
                sequence=int(x["sequence"]),
                due_date=date.fromisoformat(x["dueDate"]),
                nominal_remaining_cents=parse_cents_string(x["nominalRemainingCents"], require_positive=True),
                paid_cents=parse_cents_string(x["paidCents"]),
                discount_cents=parse_cents_string(x["discountCents"]),
                payment_id=x.get("paymentId"),
                cash_transaction_id=x.get("cashTransactionId"),
                adjustment_id=x.get("adjustmentId"),
                created_at=parse_utc(x["createdAt"]),
            )
            for x in payload.get("loanInstallmentAnticipationItems", [])
        ),
        recurring_rules=tuple(
            RecurringRule(
                id=x["id"],
                type=CategoryType(x["type"]),
                payment_method=RecurringPaymentMethod(x["paymentMethod"]),
                description=x["description"],
                expected_amount_cents=parse_cents_string(x["expectedAmountCents"], require_positive=True),
                category_id=x["categoryId"],
                detail=x.get("detail"),
                account_id=x.get("accountId"),
                card_id=x.get("cardId"),
                frequency=RecurringFrequency(x["frequency"]),
                interval_value=int(x["intervalValue"]),
                start_date=date.fromisoformat(x["startDate"]),
                end_date=date.fromisoformat(x["endDate"]) if x.get("endDate") else None,
                active=bool(x["active"]),
                note=x.get("note"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
                schedule_mode=RecurringScheduleMode(x.get("scheduleMode") or RecurringScheduleMode.FIXED_DAY.value),
                business_day_adjustment=BusinessDayAdjustment(
                    x.get("businessDayAdjustment") or BusinessDayAdjustment.NONE.value
                ),
                business_day_index=int(x["businessDayIndex"]) if x.get("businessDayIndex") is not None else None,
                holiday_calendar=HolidayCalendar(x.get("holidayCalendar") or HolidayCalendar.BR_NATIONAL.value),
            )
            for x in payload.get("recurringRules", [])
        ),
        recurring_occurrences=tuple(
            RecurringOccurrence(
                id=x["id"],
                rule_id=x["ruleId"],
                planned_date=date.fromisoformat(x["plannedDate"]),
                effective_date=date.fromisoformat(x["effectiveDate"]),
                planned_amount_cents=parse_cents_string(x["plannedAmountCents"], require_positive=True),
                status=OccurrenceStatus(x["status"]),
                realized_source_type=x.get("realizedSourceType"),
                realized_source_id=x.get("realizedSourceId"),
                override_description=x.get("overrideDescription"),
                override_note=x.get("overrideNote"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("recurringOccurrences", [])
        ),
        budgets=tuple(
            Budget(
                id=x["id"],
                category_id=x["categoryId"],
                year_month=YearMonth.parse(x["yearMonth"]),
                limit_cents=parse_cents_string(x["limitCents"], require_positive=True),
                warning_threshold_percent=int(x["warningThresholdPercent"]),
                exceeded_threshold_percent=int(x["exceededThresholdPercent"]),
                repeat_following_months=bool(x["repeatFollowingMonths"]),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("budgets", [])
        ),
        goals=tuple(
            Goal(
                id=x["id"],
                name=x["name"],
                target_cents=parse_cents_string(x["targetCents"], require_positive=True),
                deadline=date.fromisoformat(x["deadline"]) if x.get("deadline") else None,
                color_hex=int(x["colorHex"]),
                icon_name=x["iconName"],
                state=GoalState(x["state"]),
                note=x.get("note"),
                created_at=parse_utc(x["createdAt"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("goals", [])
        ),
        goal_reservation_events=tuple(
            GoalReservationEvent(
                id=x["id"],
                goal_id=x["goalId"],
                account_id=x["accountId"],
                signed_amount_cents=parse_cents_string(x["signedAmountCents"]),
                date=date.fromisoformat(x["date"]),
                note=x.get("note"),
                linked_transfer_id=x.get("linkedTransferId"),
                created_at=parse_utc(x["createdAt"]),
            )
            for x in payload.get("goalReservationEvents", [])
        ),
        reminder_preferences=tuple(
            ReminderPreference(
                id=x["id"],
                type=ReminderType(x["type"]),
                enabled=bool(x["enabled"]),
                days_before=int(x["daysBefore"]),
                preferred_hour=int(x["preferredHour"]),
                preferred_minute=int(x["preferredMinute"]),
                updated_at=parse_utc(x["updatedAt"]),
            )
            for x in payload.get("reminderPreferences", [])
        ),
    )


def replace_financial_tables_in_transaction(db: Session, snapshot: FinanceSnapshot) -> list[tuple[str, str, dict[str, Any]]]:
    """
    Atomically wipes and reinserts all financial tables in exact DAG topological order
    within the caller's open transaction. Returns [(entity_type, entity_id, serialized_data), ...].
    """
    # Delete children before parents (reverse DAG order)
    for model in (
        ReminderPreferenceRecord,
        GoalReservationEventRecord,
        GoalRecord,
        BudgetRecord,
        RecurringOccurrenceRecord,
        RecurringRuleRecord,
        LoanAdjustmentRecord,
        LoanPaymentRecord,
        LoanInstallmentAnticipationItemRecord,
        LoanInstallmentAnticipationRecord,
        LoanInstallmentRecord,
        LoanRecord,
        CreditAdjustmentRecord,
        CreditInstallmentAnticipationItemRecord,
        CreditInstallmentAnticipationRecord,
        InvoiceAllocationRecord,
        InvoicePaymentRecord,
        CreditInstallmentRecord,
        InvoiceRecord,
        CreditPurchaseRecord,
        TransferRecord,
        TransactionRecord,
        CreditCardRecord,
        CategoryRecord,
        AccountRecord,
    ):
        db.execute(delete(model))
    db.flush()

    inserted: list[tuple[str, str, dict[str, Any]]] = []

    def add_all(entity_type: str, records: list[Any]) -> None:
        if not records:
            return
        db.add_all(records)
        db.flush()
        for r in records:
            inserted.append((entity_type, r.id, serialize_entity(entity_type, r)))

    add_all(
        "account",
        [
            AccountRecord(
                id=a.id,
                name=a.name,
                type=a.type.value,
                opening_balance_cents=a.opening_balance_cents,
                opening_date=a.opening_date,
                color_hex=a.color_hex,
                icon_name=a.icon_name,
                archived=a.archived,
                created_at=ensure_utc(a.created_at),
                updated_at=ensure_utc(a.updated_at),
            )
            for a in snapshot.accounts
        ],
    )
    add_all(
        "category",
        [
            CategoryRecord(
                id=c.id,
                type=c.type.value,
                name=c.name,
                color_hex=c.color_hex,
                icon_name=c.icon_name,
                archived=c.archived,
                created_at=ensure_utc(c.created_at),
                updated_at=ensure_utc(c.updated_at),
            )
            for c in snapshot.categories
        ],
    )
    add_all(
        "credit_card",
        [
            CreditCardRecord(
                id=c.id,
                account_id=c.account_id,
                name=c.name,
                limit_cents=c.limit_cents,
                closing_day=c.closing_day,
                due_day=c.due_day,
                color_hex=c.color_hex,
                archived=c.archived,
                created_at=ensure_utc(c.created_at),
                updated_at=ensure_utc(c.updated_at),
            )
            for c in snapshot.credit_cards
        ],
    )
    add_all(
        "transaction",
        [
            TransactionRecord(
                id=t.id,
                type=t.type.value,
                direction=t.direction.value,
                description=t.description,
                amount_cents=t.amount_cents,
                category_id=t.category_id,
                detail=t.detail,
                date=t.date,
                time=t.time,
                note=t.note,
                account_id=t.account_id,
                source_type=t.source_type,
                source_id=t.source_id,
                created_at=ensure_utc(t.created_at),
                updated_at=ensure_utc(t.updated_at),
            )
            for t in snapshot.transactions
        ],
    )
    add_all(
        "transfer",
        [
            TransferRecord(
                id=tr.id,
                from_account_id=tr.from_account_id,
                to_account_id=tr.to_account_id,
                amount_cents=tr.amount_cents,
                date=tr.date,
                time=tr.time,
                note=tr.note,
                out_transaction_id=tr.out_transaction_id,
                in_transaction_id=tr.in_transaction_id,
                created_at=ensure_utc(tr.created_at),
                updated_at=ensure_utc(tr.updated_at),
            )
            for tr in snapshot.transfers
        ],
    )
    add_all(
        "credit_purchase",
        [
            CreditPurchaseRecord(
                id=p.id,
                card_id=p.card_id,
                category_id=p.category_id,
                description=p.description,
                detail=p.detail,
                total_cents=p.total_cents,
                date=p.date,
                time=p.time,
                installment_count=p.installment_count,
                first_cycle=str(p.first_cycle),
                historical_paid_count=p.historical_paid_count,
                note=p.note,
                created_at=ensure_utc(p.created_at),
                updated_at=ensure_utc(p.updated_at),
            )
            for p in snapshot.credit_purchases
        ],
    )
    add_all(
        "invoice",
        [
            InvoiceRecord(
                id=i.id,
                card_id=i.card_id,
                cycle=str(i.cycle),
                closing_date=i.closing_date,
                due_date=i.due_date,
                created_at=ensure_utc(i.created_at),
                updated_at=ensure_utc(i.updated_at),
            )
            for i in snapshot.invoices
        ],
    )
    add_all(
        "credit_installment",
        [
            CreditInstallmentRecord(
                id=ci.id,
                purchase_id=ci.purchase_id,
                invoice_id=ci.invoice_id,
                sequence=ci.sequence,
                amount_cents=ci.amount_cents,
                historical_paid_cents=ci.historical_paid_cents,
                created_at=ensure_utc(ci.created_at),
                updated_at=ensure_utc(ci.updated_at),
            )
            for ci in snapshot.credit_installments
        ],
    )
    add_all(
        "invoice_payment",
        [
            InvoicePaymentRecord(
                id=ip.id,
                invoice_id=ip.invoice_id,
                account_id=ip.account_id,
                amount_cents=ip.amount_cents,
                date=ip.date,
                time=ip.time,
                cash_transaction_id=ip.cash_transaction_id,
                note=ip.note,
                created_at=ensure_utc(ip.created_at),
                updated_at=ensure_utc(ip.updated_at),
            )
            for ip in snapshot.invoice_payments
        ],
    )
    add_all(
        "invoice_allocation",
        [
            InvoiceAllocationRecord(
                id=a.id,
                payment_id=a.payment_id,
                installment_id=a.installment_id,
                amount_cents=a.amount_cents,
                created_at=ensure_utc(a.created_at),
            )
            for a in snapshot.invoice_allocations
        ],
    )
    add_all(
        "credit_installment_anticipation",
        [
            CreditInstallmentAnticipationRecord(
                id=a.id,
                purchase_id=a.purchase_id,
                card_id=a.card_id,
                target_invoice_id=a.target_invoice_id,
                target_cycle=str(a.target_cycle),
                date=a.date,
                nominal_total_cents=a.nominal_total_cents,
                discount_cents=a.discount_cents,
                net_total_cents=a.net_total_cents,
                note=a.note,
                status=a.status.value,
                reversed_at=ensure_utc(a.reversed_at) if a.reversed_at else None,
                reversal_reason=a.reversal_reason,
                created_at=ensure_utc(a.created_at),
                updated_at=ensure_utc(a.updated_at),
            )
            for a in snapshot.credit_installment_anticipations
        ],
    )
    add_all(
        "credit_installment_anticipation_item",
        [
            CreditInstallmentAnticipationItemRecord(
                id=it.id,
                anticipation_id=it.anticipation_id,
                installment_id=it.installment_id,
                sequence=it.sequence,
                from_invoice_id=it.from_invoice_id,
                from_cycle=str(it.from_cycle),
                to_invoice_id=it.to_invoice_id,
                to_cycle=str(it.to_cycle),
                nominal_amount_cents=it.nominal_amount_cents,
                discount_allocated_cents=it.discount_allocated_cents,
                net_amount_cents=it.net_amount_cents,
                created_at=ensure_utc(it.created_at),
            )
            for it in snapshot.credit_installment_anticipation_items
        ],
    )
    add_all(
        "credit_adjustment",
        [
            CreditAdjustmentRecord(
                id=ca.id,
                purchase_id=ca.purchase_id,
                invoice_id=ca.invoice_id,
                installment_id=ca.installment_id,
                anticipation_id=ca.anticipation_id,
                kind=ca.kind.value,
                amount_cents=ca.amount_cents,
                date=ca.date,
                reason=ca.reason,
                created_at=ensure_utc(ca.created_at),
                updated_at=ensure_utc(ca.updated_at),
            )
            for ca in snapshot.credit_adjustments
        ],
    )
    add_all(
        "loan",
        [
            LoanRecord(
                id=l.id,
                lender=l.lender,
                name=l.name,
                principal_cents=l.principal_cents,
                total_contracted_cents=l.total_contracted_cents,
                interest_and_fees_cents=l.interest_and_fees_cents,
                date=l.date,
                time=l.time,
                received_account_id=l.received_account_id,
                default_payer_account_id=l.default_payer_account_id,
                installment_count=l.installment_count,
                historical_paid_count=l.historical_paid_count,
                is_preexisting=l.is_preexisting,
                note=l.note,
                disbursement_transaction_id=l.disbursement_transaction_id,
                created_at=ensure_utc(l.created_at),
                updated_at=ensure_utc(l.updated_at),
            )
            for l in snapshot.loans
        ],
    )
    add_all(
        "loan_installment",
        [
            LoanInstallmentRecord(
                id=li.id,
                loan_id=li.loan_id,
                sequence=li.sequence,
                due_date=li.due_date,
                amount_cents=li.amount_cents,
                historical_paid_cents=li.historical_paid_cents,
                created_at=ensure_utc(li.created_at),
                updated_at=ensure_utc(li.updated_at),
            )
            for li in snapshot.loan_installments
        ],
    )
    add_all(
        "loan_installment_anticipation",
        [
            LoanInstallmentAnticipationRecord(
                id=a.id,
                loan_id=a.loan_id,
                account_id=a.account_id,
                date=a.date,
                time=a.time,
                nominal_total_cents=a.nominal_total_cents,
                actual_pay_cents=a.actual_pay_cents,
                discount_cents=a.discount_cents,
                note=a.note,
                status=a.status.value,
                reversed_at=ensure_utc(a.reversed_at) if a.reversed_at else None,
                reversal_reason=a.reversal_reason,
                created_at=ensure_utc(a.created_at),
                updated_at=ensure_utc(a.updated_at),
            )
            for a in snapshot.loan_installment_anticipations
        ],
    )
    add_all(
        "loan_installment_anticipation_item",
        [
            LoanInstallmentAnticipationItemRecord(
                id=it.id,
                anticipation_id=it.anticipation_id,
                installment_id=it.installment_id,
                sequence=it.sequence,
                due_date=it.due_date,
                nominal_remaining_cents=it.nominal_remaining_cents,
                paid_cents=it.paid_cents,
                discount_cents=it.discount_cents,
                payment_id=it.payment_id,
                cash_transaction_id=it.cash_transaction_id,
                adjustment_id=it.adjustment_id,
                created_at=ensure_utc(it.created_at),
            )
            for it in snapshot.loan_installment_anticipation_items
        ],
    )
    add_all(
        "loan_payment",
        [
            LoanPaymentRecord(
                id=lp.id,
                installment_id=lp.installment_id,
                account_id=lp.account_id,
                anticipation_id=lp.anticipation_id,
                settlement_group_id=lp.settlement_group_id,
                amount_cents=lp.amount_cents,
                date=lp.date,
                time=lp.time,
                cash_transaction_id=lp.cash_transaction_id,
                note=lp.note,
                created_at=ensure_utc(lp.created_at),
                updated_at=ensure_utc(lp.updated_at),
            )
            for lp in snapshot.loan_payments
        ],
    )
    add_all(
        "loan_adjustment",
        [
            LoanAdjustmentRecord(
                id=la.id,
                loan_id=la.loan_id,
                installment_id=la.installment_id,
                anticipation_id=la.anticipation_id,
                settlement_group_id=la.settlement_group_id,
                reduction_cents=la.reduction_cents,
                date=la.date,
                reason=la.reason,
                created_at=ensure_utc(la.created_at),
                updated_at=ensure_utc(la.updated_at),
            )
            for la in snapshot.loan_adjustments
        ],
    )
    add_all(
        "recurring_rule",
        [
            RecurringRuleRecord(
                id=r.id,
                type=r.type.value,
                payment_method=r.payment_method.value,
                description=r.description,
                expected_amount_cents=r.expected_amount_cents,
                category_id=r.category_id,
                detail=r.detail,
                account_id=r.account_id,
                card_id=r.card_id,
                frequency=r.frequency.value,
                interval_value=r.interval_value,
                start_date=r.start_date,
                end_date=r.end_date,
                active=r.active,
                note=r.note,
                schedule_mode=r.schedule_mode.value,
                business_day_adjustment=r.business_day_adjustment.value,
                business_day_index=r.business_day_index,
                holiday_calendar=r.holiday_calendar.value,
                created_at=ensure_utc(r.created_at),
                updated_at=ensure_utc(r.updated_at),
            )
            for r in snapshot.recurring_rules
        ],
    )
    add_all(
        "recurring_occurrence",
        [
            RecurringOccurrenceRecord(
                id=o.id,
                rule_id=o.rule_id,
                planned_date=o.planned_date,
                effective_date=o.effective_date,
                planned_amount_cents=o.planned_amount_cents,
                status=o.status.value,
                realized_source_type=o.realized_source_type,
                realized_source_id=o.realized_source_id,
                override_description=o.override_description,
                override_note=o.override_note,
                created_at=ensure_utc(o.created_at),
                updated_at=ensure_utc(o.updated_at),
            )
            for o in snapshot.recurring_occurrences
        ],
    )
    add_all(
        "budget",
        [
            BudgetRecord(
                id=b.id,
                category_id=b.category_id,
                year_month=str(b.year_month),
                limit_cents=b.limit_cents,
                warning_threshold_percent=b.warning_threshold_percent,
                exceeded_threshold_percent=b.exceeded_threshold_percent,
                repeat_following_months=b.repeat_following_months,
                created_at=ensure_utc(b.created_at),
                updated_at=ensure_utc(b.updated_at),
            )
            for b in snapshot.budgets
        ],
    )
    add_all(
        "goal",
        [
            GoalRecord(
                id=g.id,
                name=g.name,
                target_cents=g.target_cents,
                deadline=g.deadline,
                color_hex=g.color_hex,
                icon_name=g.icon_name,
                state=g.state.value,
                note=g.note,
                created_at=ensure_utc(g.created_at),
                updated_at=ensure_utc(g.updated_at),
            )
            for g in snapshot.goals
        ],
    )
    add_all(
        "goal_reservation_event",
        [
            GoalReservationEventRecord(
                id=e.id,
                goal_id=e.goal_id,
                account_id=e.account_id,
                signed_amount_cents=e.signed_amount_cents,
                date=e.date,
                note=e.note,
                linked_transfer_id=e.linked_transfer_id,
                created_at=ensure_utc(e.created_at),
            )
            for e in snapshot.goal_reservation_events
        ],
    )
    add_all(
        "reminder_preference",
        [
            ReminderPreferenceRecord(
                id=p.id,
                type=p.type.value,
                enabled=p.enabled,
                days_before=p.days_before,
                preferred_hour=p.preferred_hour,
                preferred_minute=p.preferred_minute,
                updated_at=ensure_utc(p.updated_at),
            )
            for p in snapshot.reminder_preferences
        ],
    )
    return inserted

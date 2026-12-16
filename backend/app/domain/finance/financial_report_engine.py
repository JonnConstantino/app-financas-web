from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from app.domain.dates import DateRange, YearMonth
from app.domain.enums import (
    CategoryType,
    CreditAdjustmentKind,
    FinancialMode,
    InvoiceStatus,
    OccurrenceStatus,
    RecurringPaymentMethod,
    TransactionType,
)
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import Category, FinanceSnapshot
from app.domain.money import calculate_percentage

DEBT_SERVICE_CATEGORY_ID = "__DEBT_SERVICE__"
DEBT_SERVICE_CATEGORY_NAME = "Dívidas / Empréstimos"
DEBT_SERVICE_CATEGORY_COLOR = 0xFFD97706

_INVOICE_STATUS_LABELS: dict[InvoiceStatus, str] = {
    InvoiceStatus.OPEN: "Aberta",
    InvoiceStatus.CLOSED: "Fechada",
    InvoiceStatus.PARTIALLY_PAID: "Parcialmente paga",
    InvoiceStatus.PAID: "Paga",
    InvoiceStatus.OVERDUE: "Vencida",
}


class CommitmentKind(StrEnum):
    INVOICE = "INVOICE"
    LOAN_INSTALLMENT = "LOAN_INSTALLMENT"
    RECURRING_EXPENSE = "RECURRING_EXPENSE"
    RECURRING_INCOME = "RECURRING_INCOME"


@dataclass(frozen=True)
class ReportFilter:
    date_range: DateRange
    mode: FinancialMode = FinancialMode.BUDGET
    account_id: str | None = None
    card_id: str | None = None
    category_id: str | None = None


@dataclass(frozen=True)
class CategoryBreakdownItem:
    category_id: str
    category_name: str
    color_hex: int
    archived: bool
    total_cents: int
    percentage: float
    item_count: int
    gross_cents: int
    refund_cents: int
    anticipation_discount_cents: int = 0
    other_debt_reduction_cents: int = 0


@dataclass(frozen=True)
class PeriodComparison:
    current_cents: int
    previous_cents: int
    delta_cents: int
    delta_percent: float | None
    has_baseline: bool


@dataclass(frozen=True)
class PeriodFinancialReport:
    filter: ReportFilter
    income_cents: int
    expense_cents: int
    realized_expense_cents: int
    pending_expense_cents: int
    loan_disbursement_cents: int
    result_cents: int
    expense_breakdown: list[CategoryBreakdownItem]
    income_breakdown: list[CategoryBreakdownItem]
    total_credit_card_debt_cents: int
    total_loan_debt_cents: int
    total_debt_remaining_cents: int
    gross_expense_cents: int
    refunds_cents: int
    anticipation_discounts_cents: int = 0
    other_debt_reductions_cents: int = 0


@dataclass(frozen=True)
class UpcomingCommitment:
    id: str
    kind: CommitmentKind
    title: str
    subtitle: str
    due_date: date
    amount_cents: int
    is_overdue: bool
    is_income: bool
    reference_id: str


@dataclass(frozen=True)
class CalendarDayData:
    date: date
    realized_expense_cents: int
    pending_expense_cents: int
    realized_income_cents: int
    pending_income_cents: int
    transfer_cents: int
    has_future_commitment: bool
    has_overdue_commitment: bool
    intensity_level: int
    item_count: int


@dataclass(frozen=True)
class CalendarMonthSummary:
    year_month: YearMonth
    mode: FinancialMode
    show_income_heatmap: bool
    days: dict[date, CalendarDayData]
    total_realized_expense_cents: int
    total_pending_expense_cents: int
    total_realized_income_cents: int
    total_pending_income_cents: int
    total_transfer_cents: int


@dataclass
class _CategoryAccumulator:
    gross_cents: int = 0
    refund_cents: int = 0
    anticipation_discount_cents: int = 0
    other_debt_reduction_cents: int = 0
    item_count: int = 0


class FinancialReportEngine:
    """Exact port of Kotlin FinancialReportEngine (post-REVIEW_REPORT.md)."""

    @staticmethod
    def compute_period_report(
        snapshot: FinanceSnapshot,
        flt: ReportFilter,
        as_of_date: date,
    ) -> PeriodFinancialReport:
        categories_by_id = {c.id: c for c in snapshot.categories}
        purchases_by_id = {p.id: p for p in snapshot.credit_purchases}
        cards_by_id = {c.id: c for c in snapshot.credit_cards}
        invoice_summaries = CreditCardEngine.build_invoice_summaries(snapshot, as_of_date)
        loan_summaries = LoanEngine.build_loan_summaries(snapshot, as_of_date)

        # 1. Income: strictly RECEIPT in range
        matching_receipts = [
            tx
            for tx in snapshot.transactions
            if tx.type == TransactionType.RECEIPT
            and flt.date_range.contains(tx.date)
            and (flt.account_id is None or tx.account_id == flt.account_id)
            and flt.card_id is None
            and (flt.category_id is None or tx.category_id == flt.category_id)
        ]
        income_cents = sum(tx.amount_cents for tx in matching_receipts)

        loan_disbursements = sum(
            tx.amount_cents
            for tx in snapshot.transactions
            if tx.type == TransactionType.LOAN_DISBURSEMENT
            and flt.date_range.contains(tx.date)
            and (flt.account_id is None or tx.account_id == flt.account_id)
            and flt.card_id is None
        )

        income_buckets: dict[str, _CategoryAccumulator] = {}
        for tx in matching_receipts:
            cat_id = tx.category_id or "uncategorized"
            acc = income_buckets.setdefault(cat_id, _CategoryAccumulator())
            acc.gross_cents += tx.amount_cents
            acc.item_count += 1

        # 2. Expenses according to FinancialMode (no clamping negative refunds to zero)
        expense_buckets: dict[str, _CategoryAccumulator] = {}
        gross_expense_cents = 0
        refunds_cents = 0
        anticipation_discounts_cents = 0
        other_debt_reductions_cents = 0
        realized_expense_cents = 0
        pending_expense_cents = 0

        if flt.mode == FinancialMode.BUDGET:
            if flt.card_id is None:
                for tx in snapshot.transactions:
                    if tx.type != TransactionType.DIRECT_EXPENSE:
                        continue
                    if not flt.date_range.contains(tx.date):
                        continue
                    if flt.account_id is not None and tx.account_id != flt.account_id:
                        continue
                    if flt.category_id is not None and tx.category_id != flt.category_id:
                        continue
                    cat_id = tx.category_id or "uncategorized"
                    acc = expense_buckets.setdefault(cat_id, _CategoryAccumulator())
                    acc.gross_cents += tx.amount_cents
                    acc.item_count += 1
                    gross_expense_cents += tx.amount_cents
                    if tx.date > as_of_date:
                        pending_expense_cents += tx.amount_cents
                    else:
                        realized_expense_cents += tx.amount_cents

            for inv_summary in invoice_summaries:
                if not flt.date_range.contains(inv_summary.invoice.due_date):
                    continue
                if flt.card_id is not None and inv_summary.card.id != flt.card_id:
                    continue
                if flt.account_id is not None and inv_summary.card.account_id != flt.account_id:
                    continue
                for item in inv_summary.items:
                    if flt.category_id is not None and item.purchase.category_id != flt.category_id:
                        continue
                    gross = item.installment.amount_cents
                    ref = item.refund_cents
                    disc = item.anticipation_discount_cents
                    if gross <= 0 and ref <= 0 and disc <= 0:
                        continue
                    acc = expense_buckets.setdefault(item.purchase.category_id, _CategoryAccumulator())
                    acc.gross_cents += gross
                    acc.refund_cents += ref
                    acc.anticipation_discount_cents += disc
                    if item.net_amount_cents > 0:
                        acc.item_count += 1
                    gross_expense_cents += gross
                    refunds_cents += ref
                    anticipation_discounts_cents += disc
                    realized_expense_cents += item.total_paid_cents
                    pending_expense_cents += item.remaining_cents

            if flt.card_id is None and (flt.category_id is None or flt.category_id == DEBT_SERVICE_CATEGORY_ID):
                for loan_summary in loan_summaries:
                    payer_acc = loan_summary.loan.default_payer_account_id or loan_summary.loan.received_account_id
                    if flt.account_id is not None and payer_acc != flt.account_id:
                        continue
                    for inst in loan_summary.installments:
                        if not flt.date_range.contains(inst.installment.due_date):
                            continue
                        gross = inst.installment.amount_cents
                        ant_disc = inst.anticipation_discount_cents
                        other_red = inst.other_reduction_cents
                        if gross <= 0 and ant_disc <= 0 and other_red <= 0:
                            continue
                        acc = expense_buckets.setdefault(DEBT_SERVICE_CATEGORY_ID, _CategoryAccumulator())
                        acc.gross_cents += gross
                        acc.anticipation_discount_cents += ant_disc
                        acc.other_debt_reduction_cents += other_red
                        if inst.net_amount_cents > 0:
                            acc.item_count += 1
                        gross_expense_cents += gross
                        anticipation_discounts_cents += ant_disc
                        other_debt_reductions_cents += other_red
                        realized_expense_cents += inst.total_paid_cents
                        pending_expense_cents += inst.remaining_cents

        elif flt.mode == FinancialMode.CASH:
            if flt.card_id is None:
                for tx in snapshot.transactions:
                    if not flt.date_range.contains(tx.date):
                        continue
                    if flt.account_id is not None and tx.account_id != flt.account_id:
                        continue
                    if tx.type == TransactionType.DIRECT_EXPENSE:
                        if flt.category_id is not None and tx.category_id != flt.category_id:
                            continue
                        cat_id = tx.category_id or "uncategorized"
                        acc = expense_buckets.setdefault(cat_id, _CategoryAccumulator())
                        acc.gross_cents += tx.amount_cents
                        acc.item_count += 1
                        gross_expense_cents += tx.amount_cents
                        realized_expense_cents += tx.amount_cents
                    elif tx.type == TransactionType.LOAN_PAYMENT:
                        if flt.category_id is not None and flt.category_id != DEBT_SERVICE_CATEGORY_ID:
                            continue
                        acc = expense_buckets.setdefault(DEBT_SERVICE_CATEGORY_ID, _CategoryAccumulator())
                        acc.gross_cents += tx.amount_cents
                        acc.item_count += 1
                        gross_expense_cents += tx.amount_cents
                        realized_expense_cents += tx.amount_cents

            installments_by_id = {i.id: i for i in snapshot.credit_installments}
            invoices_by_id = {i.id: i for i in snapshot.invoices}
            allocs_by_payment: dict[str, list] = defaultdict(list)
            for alloc in snapshot.invoice_allocations:
                allocs_by_payment[alloc.payment_id].append(alloc)

            for payment in snapshot.invoice_payments:
                if not flt.date_range.contains(payment.date):
                    continue
                if flt.account_id is not None and payment.account_id != flt.account_id:
                    continue
                invoice = invoices_by_id.get(payment.invoice_id)
                if flt.card_id is not None and (invoice is None or invoice.card_id != flt.card_id):
                    continue
                allocs = allocs_by_payment.get(payment.id, [])
                if not allocs:
                    if flt.category_id is None:
                        acc = expense_buckets.setdefault("uncategorized", _CategoryAccumulator())
                        acc.gross_cents += payment.amount_cents
                        acc.item_count += 1
                        gross_expense_cents += payment.amount_cents
                        realized_expense_cents += payment.amount_cents
                else:
                    for alloc in allocs:
                        inst = installments_by_id.get(alloc.installment_id)
                        if inst is None:
                            continue
                        purchase = purchases_by_id.get(inst.purchase_id)
                        if purchase is None:
                            continue
                        if flt.category_id is not None and purchase.category_id != flt.category_id:
                            continue
                        acc = expense_buckets.setdefault(purchase.category_id, _CategoryAccumulator())
                        acc.gross_cents += alloc.amount_cents
                        acc.item_count += 1
                        gross_expense_cents += alloc.amount_cents
                        realized_expense_cents += alloc.amount_cents

        elif flt.mode == FinancialMode.PURCHASES:
            if flt.card_id is None:
                for tx in snapshot.transactions:
                    if tx.type != TransactionType.DIRECT_EXPENSE:
                        continue
                    if not flt.date_range.contains(tx.date):
                        continue
                    if flt.account_id is not None and tx.account_id != flt.account_id:
                        continue
                    if flt.category_id is not None and tx.category_id != flt.category_id:
                        continue
                    cat_id = tx.category_id or "uncategorized"
                    acc = expense_buckets.setdefault(cat_id, _CategoryAccumulator())
                    acc.gross_cents += tx.amount_cents
                    acc.item_count += 1
                    gross_expense_cents += tx.amount_cents
                    realized_expense_cents += tx.amount_cents

            for purchase in snapshot.credit_purchases:
                if not flt.date_range.contains(purchase.date):
                    continue
                if flt.card_id is not None and purchase.card_id != flt.card_id:
                    continue
                card = cards_by_id.get(purchase.card_id)
                if flt.account_id is not None and (card is None or card.account_id != flt.account_id):
                    continue
                if flt.category_id is not None and purchase.category_id != flt.category_id:
                    continue
                acc = expense_buckets.setdefault(purchase.category_id, _CategoryAccumulator())
                acc.gross_cents += purchase.total_cents
                acc.item_count += 1
                gross_expense_cents += purchase.total_cents
                realized_expense_cents += purchase.total_cents

            for adj in snapshot.credit_adjustments:
                purchase = purchases_by_id.get(adj.purchase_id)
                if purchase is None:
                    continue
                if flt.card_id is not None and purchase.card_id != flt.card_id:
                    continue
                card = cards_by_id.get(purchase.card_id)
                if flt.account_id is not None and (card is None or card.account_id != flt.account_id):
                    continue
                if flt.category_id is not None and purchase.category_id != flt.category_id:
                    continue
                if adj.kind == CreditAdjustmentKind.ANTICIPATION_DISCOUNT:
                    # Anticipation discounts reduce the net acquisition cost in the original purchase's period
                    # while respecting historical as_of_date queries.
                    if adj.date > as_of_date:
                        continue
                    if not flt.date_range.contains(purchase.date):
                        continue
                    acc = expense_buckets.setdefault(purchase.category_id, _CategoryAccumulator())
                    acc.anticipation_discount_cents += adj.amount_cents
                    anticipation_discounts_cents += adj.amount_cents
                    realized_expense_cents -= adj.amount_cents
                else:
                    if not flt.date_range.contains(adj.date):
                        continue
                    acc = expense_buckets.setdefault(purchase.category_id, _CategoryAccumulator())
                    acc.refund_cents += adj.amount_cents
                    refunds_cents += adj.amount_cents
                    realized_expense_cents -= adj.amount_cents

        total_expense_cents = (
            gross_expense_cents - refunds_cents - anticipation_discounts_cents - other_debt_reductions_cents
        )
        expense_breakdown = FinancialReportEngine._build_breakdown(expense_buckets, categories_by_id)
        income_breakdown = FinancialReportEngine._build_breakdown(income_buckets, categories_by_id)

        total_card_debt = sum(inv.remaining_cents for inv in invoice_summaries)
        total_loan_debt = sum(loan.remaining_cents for loan in loan_summaries)

        return PeriodFinancialReport(
            filter=flt,
            income_cents=income_cents,
            expense_cents=total_expense_cents,
            realized_expense_cents=realized_expense_cents,
            pending_expense_cents=pending_expense_cents,
            loan_disbursement_cents=loan_disbursements,
            result_cents=income_cents - total_expense_cents,
            expense_breakdown=expense_breakdown,
            income_breakdown=income_breakdown,
            total_credit_card_debt_cents=total_card_debt,
            total_loan_debt_cents=total_loan_debt,
            total_debt_remaining_cents=total_card_debt + total_loan_debt,
            gross_expense_cents=gross_expense_cents,
            refunds_cents=refunds_cents,
            anticipation_discounts_cents=anticipation_discounts_cents,
            other_debt_reductions_cents=other_debt_reductions_cents,
        )

    @staticmethod
    def _build_breakdown(
        buckets: dict[str, _CategoryAccumulator],
        categories_by_id: dict[str, Category],
    ) -> list[CategoryBreakdownItem]:
        active = {
            cid: acc
            for cid, acc in buckets.items()
            if acc.gross_cents > 0
            or acc.refund_cents > 0
            or acc.anticipation_discount_cents > 0
            or acc.other_debt_reduction_cents > 0
        }
        positive_pool = sum(
            max(
                0,
                acc.gross_cents - acc.refund_cents - acc.anticipation_discount_cents - acc.other_debt_reduction_cents,
            )
            for acc in active.values()
        )

        items: list[CategoryBreakdownItem] = []
        for cat_id, acc in active.items():
            net_cents = (
                acc.gross_cents - acc.refund_cents - acc.anticipation_discount_cents - acc.other_debt_reduction_cents
            )
            cat = categories_by_id.get(cat_id)
            if cat_id == DEBT_SERVICE_CATEGORY_ID:
                name = DEBT_SERVICE_CATEGORY_NAME
                color = DEBT_SERVICE_CATEGORY_COLOR
            elif cat is not None:
                name = cat.name
                color = cat.color_hex
            else:
                name = "Sem categoria"
                color = 0xFF64748B
            pct = calculate_percentage(net_cents, positive_pool) if net_cents > 0 else 0.0
            items.append(
                CategoryBreakdownItem(
                    category_id=cat_id,
                    category_name=name,
                    color_hex=color,
                    archived=cat.archived if cat else False,
                    total_cents=net_cents,
                    percentage=pct,
                    item_count=acc.item_count,
                    gross_cents=acc.gross_cents,
                    refund_cents=acc.refund_cents,
                    anticipation_discount_cents=acc.anticipation_discount_cents,
                    other_debt_reduction_cents=acc.other_debt_reduction_cents,
                )
            )
        return sorted(items, key=lambda x: (-x.total_cents, x.category_name))

    @staticmethod
    def compare_values(current_cents: int, previous_cents: int) -> PeriodComparison:
        delta = current_cents - previous_cents
        has_baseline = previous_cents > 0
        pct = calculate_percentage(delta, previous_cents) if has_baseline else None
        return PeriodComparison(
            current_cents=current_cents,
            previous_cents=previous_cents,
            delta_cents=delta,
            delta_percent=pct,
            has_baseline=has_baseline,
        )

    @staticmethod
    def compute_upcoming_commitments(
        snapshot: FinanceSnapshot,
        as_of_date: date,
        horizon_days: int = 45,
    ) -> list[UpcomingCommitment]:
        end_date = as_of_date + timedelta(days=horizon_days)
        items: list[UpcomingCommitment] = []

        for inv in CreditCardEngine.build_invoice_summaries(snapshot, as_of_date):
            if inv.remaining_cents <= 0 or inv.invoice.due_date > end_date:
                continue
            items.append(
                UpcomingCommitment(
                    id=f"inv_{inv.invoice.id}",
                    kind=CommitmentKind.INVOICE,
                    title=f"Fatura {inv.card.name}",
                    subtitle=f"{_INVOICE_STATUS_LABELS[inv.status]} • {inv.invoice.cycle}",
                    due_date=inv.invoice.due_date,
                    amount_cents=inv.remaining_cents,
                    is_overdue=as_of_date > inv.invoice.due_date,
                    is_income=False,
                    reference_id=inv.invoice.id,
                )
            )

        for loan in LoanEngine.build_loan_summaries(snapshot, as_of_date):
            for inst in loan.installments:
                if inst.remaining_cents <= 0 or inst.installment.due_date > end_date:
                    continue
                items.append(
                    UpcomingCommitment(
                        id=f"loan_{inst.installment.id}",
                        kind=CommitmentKind.LOAN_INSTALLMENT,
                        title=f"{loan.loan.name} ({inst.installment.sequence}/{loan.loan.installment_count})",
                        subtitle=loan.loan.lender,
                        due_date=inst.installment.due_date,
                        amount_cents=inst.remaining_cents,
                        is_overdue=as_of_date > inst.installment.due_date,
                        is_income=False,
                        reference_id=loan.loan.id,
                    )
                )

        rules_by_id = {r.id: r for r in snapshot.recurring_rules}
        for occ in snapshot.recurring_occurrences:
            if occ.status != OccurrenceStatus.PLANNED or occ.effective_date > end_date:
                continue
            rule = rules_by_id.get(occ.rule_id)
            if rule is None or not rule.active:
                continue
            is_income = rule.type == CategoryType.INCOME
            items.append(
                UpcomingCommitment(
                    id=f"rec_{occ.id}",
                    kind=CommitmentKind.RECURRING_INCOME if is_income else CommitmentKind.RECURRING_EXPENSE,
                    title=occ.override_description or rule.description,
                    subtitle=(
                        "Recorrência no cartão"
                        if rule.payment_method == RecurringPaymentMethod.CREDIT_CARD
                        else "Recorrência prevista"
                    ),
                    due_date=occ.effective_date,
                    amount_cents=occ.planned_amount_cents,
                    is_overdue=occ.effective_date < as_of_date,
                    is_income=is_income,
                    reference_id=occ.id,
                )
            )

        return sorted(items, key=lambda it: (it.due_date, not it.is_overdue, it.title))

    @staticmethod
    def build_calendar_month(
        snapshot: FinanceSnapshot,
        year_month: YearMonth,
        as_of_date: date,
        mode: FinancialMode = FinancialMode.BUDGET,
        show_income_heatmap: bool = False,
        account_id: str | None = None,
        card_id: str | None = None,
        category_id: str | None = None,
    ) -> CalendarMonthSummary:
        month_range = DateRange(year_month.at_day(1), year_month.at_end_of_month())
        real_exp: dict[date, int] = defaultdict(int)
        pend_exp: dict[date, int] = defaultdict(int)
        real_inc: dict[date, int] = defaultdict(int)
        pend_inc: dict[date, int] = defaultdict(int)
        transfers: dict[date, int] = defaultdict(int)
        future_flag: set[date] = set()
        overdue_flag: set[date] = set()
        counts: dict[date, int] = defaultdict(int)

        if card_id is None:
            for tx in snapshot.transactions:
                if not month_range.contains(tx.date):
                    continue
                if account_id is not None and tx.account_id != account_id:
                    continue
                if tx.type == TransactionType.DIRECT_EXPENSE:
                    if category_id is not None and tx.category_id != category_id:
                        continue
                    if tx.date > as_of_date:
                        pend_exp[tx.date] += tx.amount_cents
                        future_flag.add(tx.date)
                    else:
                        real_exp[tx.date] += tx.amount_cents
                    counts[tx.date] += 1
                elif tx.type == TransactionType.RECEIPT:
                    if category_id is not None and tx.category_id != category_id:
                        continue
                    if tx.date > as_of_date:
                        pend_inc[tx.date] += tx.amount_cents
                        future_flag.add(tx.date)
                    else:
                        real_inc[tx.date] += tx.amount_cents
                    counts[tx.date] += 1

            if category_id is None:
                for tr in snapshot.transfers:
                    if not month_range.contains(tr.date):
                        continue
                    if account_id is not None and tr.from_account_id != account_id and tr.to_account_id != account_id:
                        continue
                    transfers[tr.date] += tr.amount_cents
                    counts[tr.date] += 1

        if mode == FinancialMode.PURCHASES:
            cards_by_id = {c.id: c for c in snapshot.credit_cards}
            purchases_by_id = {p.id: p for p in snapshot.credit_purchases}
            for purchase in snapshot.credit_purchases:
                if not month_range.contains(purchase.date):
                    continue
                if card_id is not None and purchase.card_id != card_id:
                    continue
                if account_id is not None and (
                    purchase.card_id not in cards_by_id or cards_by_id[purchase.card_id].account_id != account_id
                ):
                    continue
                if category_id is not None and purchase.category_id != category_id:
                    continue
                real_exp[purchase.date] += purchase.total_cents
                counts[purchase.date] += 1
            for adj in snapshot.credit_adjustments:
                purchase = purchases_by_id.get(adj.purchase_id)
                if purchase is None:
                    continue
                if card_id is not None and purchase.card_id != card_id:
                    continue
                if account_id is not None and (
                    purchase.card_id not in cards_by_id or cards_by_id[purchase.card_id].account_id != account_id
                ):
                    continue
                if category_id is not None and purchase.category_id != category_id:
                    continue
                if adj.kind == CreditAdjustmentKind.ANTICIPATION_DISCOUNT:
                    if adj.date > as_of_date or not month_range.contains(purchase.date):
                        continue
                    real_exp[purchase.date] -= adj.amount_cents
                    counts[purchase.date] += 1
                else:
                    if not month_range.contains(adj.date):
                        continue
                    real_exp[adj.date] -= adj.amount_cents
                    counts[adj.date] += 1
        else:
            for inv in CreditCardEngine.build_invoice_summaries(snapshot, as_of_date):
                due = inv.invoice.due_date
                if not month_range.contains(due):
                    continue
                if card_id is not None and inv.card.id != card_id:
                    continue
                if account_id is not None and inv.card.account_id != account_id:
                    continue
                matching_items = [it for it in inv.items if category_id is None or it.purchase.category_id == category_id]
                if not matching_items:
                    continue
                paid_part = sum(it.total_paid_cents for it in matching_items)
                rem_part = sum(it.remaining_cents for it in matching_items)
                if paid_part > 0:
                    real_exp[due] += paid_part
                if rem_part > 0:
                    pend_exp[due] += rem_part
                    if as_of_date > due:
                        overdue_flag.add(due)
                    else:
                        future_flag.add(due)
                counts[due] += 1

        if mode != FinancialMode.PURCHASES and card_id is None and (
            category_id is None or category_id == DEBT_SERVICE_CATEGORY_ID
        ):
            for loan in LoanEngine.build_loan_summaries(snapshot, as_of_date):
                payer_acc = loan.loan.default_payer_account_id or loan.loan.received_account_id
                if account_id is not None and payer_acc != account_id:
                    continue
                for inst in loan.installments:
                    due = inst.installment.due_date
                    if not month_range.contains(due):
                        continue
                    if inst.total_paid_cents > 0:
                        real_exp[due] += inst.total_paid_cents
                    if inst.remaining_cents > 0:
                        pend_exp[due] += inst.remaining_cents
                        if as_of_date > due:
                            overdue_flag.add(due)
                        else:
                            future_flag.add(due)
                    counts[due] += 1

        rules_by_id = {r.id: r for r in snapshot.recurring_rules}
        for occ in snapshot.recurring_occurrences:
            if occ.status != OccurrenceStatus.PLANNED:
                continue
            if not month_range.contains(occ.effective_date):
                continue
            rule = rules_by_id.get(occ.rule_id)
            if rule is None or not rule.active:
                continue
            if category_id is not None and rule.category_id != category_id:
                continue
            if card_id is not None and rule.card_id != card_id:
                continue
            if account_id is not None and rule.account_id != account_id:
                continue
            d = occ.effective_date
            if rule.type == CategoryType.INCOME:
                pend_inc[d] += occ.planned_amount_cents
            else:
                pend_exp[d] += occ.planned_amount_cents
            if d < as_of_date:
                overdue_flag.add(d)
            else:
                future_flag.add(d)
            counts[d] += 1

        day_metric: dict[date, int] = {}
        for day_num in range(1, year_month.length_of_month() + 1):
            d = year_month.at_day(day_num)
            if show_income_heatmap:
                metric = max(0, real_inc.get(d, 0) + pend_inc.get(d, 0))
            else:
                metric = max(0, real_exp.get(d, 0) + pend_exp.get(d, 0))
            day_metric[d] = metric
        max_metric = max(day_metric.values(), default=0)

        days_map: dict[date, CalendarDayData] = {}
        for day_num in range(1, year_month.length_of_month() + 1):
            d = year_month.at_day(day_num)
            m = day_metric[d]
            if m <= 0 or max_metric <= 0:
                level = 0
            else:
                ratio = float(m) / float(max_metric)
                if ratio <= 0.25:
                    level = 1
                elif ratio <= 0.50:
                    level = 2
                elif ratio <= 0.75:
                    level = 3
                else:
                    level = 4
            days_map[d] = CalendarDayData(
                date=d,
                realized_expense_cents=real_exp.get(d, 0),
                pending_expense_cents=pend_exp.get(d, 0),
                realized_income_cents=real_inc.get(d, 0),
                pending_income_cents=pend_inc.get(d, 0),
                transfer_cents=transfers.get(d, 0),
                has_future_commitment=d in future_flag,
                has_overdue_commitment=d in overdue_flag,
                intensity_level=level,
                item_count=counts.get(d, 0),
            )

        return CalendarMonthSummary(
            year_month=year_month,
            mode=mode,
            show_income_heatmap=show_income_heatmap,
            days=days_map,
            total_realized_expense_cents=sum(real_exp.values()),
            total_pending_expense_cents=sum(pend_exp.values()),
            total_realized_income_cents=sum(real_inc.values()),
            total_pending_income_cents=sum(pend_inc.values()),
            total_transfer_cents=sum(transfers.values()),
        )

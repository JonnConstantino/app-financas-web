from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from app.domain.dates import YearMonth, compute_cycle_window, determine_default_first_cycle
from app.domain.enums import CreditAdjustmentKind, InvoiceStatus
from app.domain.finance.models import (
    Account,
    CreditAdjustment,
    CreditCard,
    CreditInstallment,
    CreditPurchase,
    FinanceSnapshot,
    Invoice,
    InvoiceAllocation,
    InvoicePayment,
)
from app.domain.money import (
    calculate_percentage,
    distribute_proportional_cents,
    split_installments,
    validate_installment_amounts,
)


@dataclass(frozen=True)
class BillingCycleWindow:
    cycle: YearMonth
    closing_date: date
    due_date: date


@dataclass(frozen=True)
class InstallmentPreviewItem:
    sequence: int
    total_count: int
    cycle: YearMonth
    closing_date: date
    due_date: date
    amount_cents: int
    is_historical_paid: bool


@dataclass(frozen=True)
class CreditInstallmentStatus:
    installment: CreditInstallment
    purchase: CreditPurchase
    invoice: Invoice
    adjusted_cents: int
    net_amount_cents: int
    allocated_paid_cents: int
    historical_paid_cents: int
    remaining_cents: int
    refund_cents: int = 0
    anticipation_discount_cents: int = 0

    @property
    def total_paid_cents(self) -> int:
        return self.historical_paid_cents + self.allocated_paid_cents

    @property
    def is_paid(self) -> bool:
        return self.remaining_cents == 0


@dataclass(frozen=True)
class InvoiceSummary:
    invoice: Invoice
    card: CreditCard
    gross_cents: int
    adjustment_cents: int
    net_total_cents: int
    historical_paid_cents: int
    cash_paid_cents: int
    total_paid_cents: int
    remaining_cents: int
    status: InvoiceStatus
    has_partial_payment: bool
    items: list[CreditInstallmentStatus]
    payments: list[InvoicePayment]
    adjustments: list[CreditAdjustment]
    refund_cents: int = 0
    anticipation_discount_cents: int = 0


@dataclass(frozen=True)
class CreditPurchaseSummary:
    purchase: CreditPurchase
    card: CreditCard
    total_cents: int
    adjustment_cents: int
    net_total_cents: int
    paid_cents: int
    remaining_cents: int
    paid_installment_count: int
    total_installment_count: int
    monetary_progress_percent: float
    count_progress_percent: float
    next_due_installment: CreditInstallmentStatus | None
    has_cash_payments: bool
    installments: list[CreditInstallmentStatus]
    refund_cents: int = 0
    anticipation_discount_cents: int = 0


@dataclass(frozen=True)
class CreditAnticipationItemPlan:
    installment_id: str
    sequence: int
    from_invoice_id: str
    from_cycle: YearMonth
    nominal_amount_cents: int
    discount_allocated_cents: int
    net_amount_cents: int


@dataclass(frozen=True)
class CreditAnticipationPlan:
    purchase_id: str
    target_cycle: YearMonth
    nominal_total_cents: int
    discount_cents: int
    net_total_cents: int
    items: list[CreditAnticipationItemPlan]


@dataclass(frozen=True)
class CreditCardSummary:
    card: CreditCard
    linked_account: Account | None
    open_debt_cents: int
    estimated_available_limit_cents: int | None
    current_invoice: InvoiceSummary | None
    upcoming_invoices: list[InvoiceSummary]


class CreditCardEngine:
    """Exact port of Kotlin CreditCardEngine (post-REVIEW_REPORT.md)."""

    @staticmethod
    def compute_cycle_window(cycle: YearMonth, closing_day: int, due_day: int) -> BillingCycleWindow:
        closing_date, due_date = compute_cycle_window(cycle, closing_day, due_day)
        return BillingCycleWindow(cycle=cycle, closing_date=closing_date, due_date=due_date)

    @staticmethod
    def determine_default_first_cycle(
        purchase_date: date,
        closing_day: int,
        due_day: int,
    ) -> BillingCycleWindow:
        chosen = determine_default_first_cycle(purchase_date, closing_day, due_day)
        return CreditCardEngine.compute_cycle_window(chosen, closing_day, due_day)

    @staticmethod
    def preview_installments(
        total_cents: int,
        installment_count: int,
        first_cycle: YearMonth,
        closing_day: int,
        due_day: int,
        historical_paid_count: int = 0,
        installment_amounts_cents: list[int] | None = None,
    ) -> list[InstallmentPreviewItem]:
        amounts = (
            validate_installment_amounts(total_cents, installment_count, installment_amounts_cents)
            if installment_amounts_cents is not None
            else split_installments(total_cents, installment_count)
        )
        safe_historical = max(0, min(historical_paid_count, installment_count))
        result: list[InstallmentPreviewItem] = []
        for idx, amount in enumerate(amounts):
            seq = idx + 1
            cycle = first_cycle.plus_months(idx)
            window = CreditCardEngine.compute_cycle_window(cycle, closing_day, due_day)
            result.append(
                InstallmentPreviewItem(
                    sequence=seq,
                    total_count=installment_count,
                    cycle=cycle,
                    closing_date=window.closing_date,
                    due_date=window.due_date,
                    amount_cents=amount,
                    is_historical_paid=seq <= safe_historical,
                )
            )
        return result

    @staticmethod
    def _allocate_adjustments_to_invoice_installments(
        invoice_installments: list[CreditInstallment],
        invoice_adjustments: list[CreditAdjustment],
    ) -> dict[str, tuple[int, int]]:
        """
        Deterministically resolves (refund_cents, anticipation_discount_cents) per installment.
        Pass 1: Adjustments targeting a specific installment_id apply directly to that installment.
        Pass 2: Purchase-level adjustments (installment_id is None) apply sequentially across
        remaining capacity of that purchase's installments in this invoice.
        """
        targeted_refund: dict[str, int] = defaultdict(int)
        targeted_discount: dict[str, int] = defaultdict(int)
        pool_refund: dict[str, int] = defaultdict(int)
        pool_discount: dict[str, int] = defaultdict(int)

        for adj in invoice_adjustments:
            is_discount = adj.kind == CreditAdjustmentKind.ANTICIPATION_DISCOUNT
            if adj.installment_id is not None:
                if is_discount:
                    targeted_discount[adj.installment_id] += adj.amount_cents
                else:
                    targeted_refund[adj.installment_id] += adj.amount_cents
            else:
                if is_discount:
                    pool_discount[adj.purchase_id] += adj.amount_cents
                else:
                    pool_refund[adj.purchase_id] += adj.amount_cents

        resolved: dict[str, tuple[int, int]] = {}
        for inst in invoice_installments:
            cap = inst.amount_cents
            # Pass 1: targeted adjustments (discount first, then refund)
            t_disc = min(targeted_discount.get(inst.id, 0), cap)
            cap -= t_disc
            t_ref = min(targeted_refund.get(inst.id, 0), cap)
            cap -= t_ref

            # Pass 2: purchase-level adjustments (legacy refunds / unlinked adjustments)
            p_disc_rem = pool_discount.get(inst.purchase_id, 0)
            p_disc = min(p_disc_rem, cap)
            pool_discount[inst.purchase_id] = p_disc_rem - p_disc
            cap -= p_disc

            p_ref_rem = pool_refund.get(inst.purchase_id, 0)
            p_ref = min(p_ref_rem, cap)
            pool_refund[inst.purchase_id] = p_ref_rem - p_ref
            cap -= p_ref

            resolved[inst.id] = (t_ref + p_ref, t_disc + p_disc)
        return resolved

    @staticmethod
    def plan_installment_anticipation(
        purchase_summary: CreditPurchaseSummary,
        installment_ids: list[str],
        target_cycle: YearMonth,
        discount_cents: int,
    ) -> CreditAnticipationPlan:
        if not installment_ids:
            raise ValueError("Selecione ao menos uma parcela para antecipar.")
        if len(installment_ids) != len(set(installment_ids)):
            raise ValueError("A seleção contém parcelas duplicadas.")
        by_id = {it.installment.id: it for it in purchase_summary.installments}
        selected: list[CreditInstallmentStatus] = []
        for iid in installment_ids:
            item = by_id.get(iid)
            if item is None:
                raise ValueError("Parcela não encontrada ou não pertence à compra informada.")
            selected.append(item)
        selected.sort(key=lambda it: (it.installment.sequence, it.installment.id))
        nominal_total = sum(it.installment.amount_cents for it in selected)
        if discount_cents < 0 or discount_cents > nominal_total:
            raise ValueError("O desconto deve estar entre R$ 0,00 e o valor nominal total antecipado.")
        disc_map = distribute_proportional_cents(
            discount_cents,
            [(it.installment.id, it.installment.sequence, it.installment.amount_cents) for it in selected],
        )
        plan_items: list[CreditAnticipationItemPlan] = []
        for it in selected:
            disc = disc_map[it.installment.id]
            plan_items.append(
                CreditAnticipationItemPlan(
                    installment_id=it.installment.id,
                    sequence=it.installment.sequence,
                    from_invoice_id=it.invoice.id,
                    from_cycle=it.invoice.cycle,
                    nominal_amount_cents=it.installment.amount_cents,
                    discount_allocated_cents=disc,
                    net_amount_cents=it.installment.amount_cents - disc,
                )
            )
        return CreditAnticipationPlan(
            purchase_id=purchase_summary.purchase.id,
            target_cycle=target_cycle,
            nominal_total_cents=nominal_total,
            discount_cents=discount_cents,
            net_total_cents=nominal_total - discount_cents,
            items=plan_items,
        )

    @staticmethod
    def compute_deterministic_allocations(
        invoice_id: str,
        payments: list[InvoicePayment],
        installments: list[CreditInstallment],
        purchases_by_id: dict[str, CreditPurchase],
        adjustments: list[CreditAdjustment],
        now: datetime,
    ) -> list[InvoiceAllocation]:
        invoice_installments = sorted(
            (i for i in installments if i.invoice_id == invoice_id),
            key=lambda i: (
                purchases_by_id[i.purchase_id].date if i.purchase_id in purchases_by_id else date.min,
                i.purchase_id,
                i.sequence,
                i.id,
            ),
        )
        invoice_adjustments = [adj for adj in adjustments if adj.invoice_id == invoice_id]
        adj_by_inst = CreditCardEngine._allocate_adjustments_to_invoice_installments(
            invoice_installments, invoice_adjustments
        )

        remaining_by_installment: dict[str, int] = {}
        for inst in invoice_installments:
            ref_cents, disc_cents = adj_by_inst.get(inst.id, (0, 0))
            applied_adj = ref_cents + disc_cents
            net_after_adj = max(0, inst.amount_cents - applied_adj)
            allocatable = max(0, net_after_adj - inst.historical_paid_cents)
            remaining_by_installment[inst.id] = allocatable

        sorted_payments = sorted(
            (p for p in payments if p.invoice_id == invoice_id),
            key=lambda p: (p.date, p.created_at, p.id),
        )

        result: list[InvoiceAllocation] = []
        for payment in sorted_payments:
            left_to_allocate = payment.amount_cents
            for inst in invoice_installments:
                if left_to_allocate <= 0:
                    break
                cap = remaining_by_installment.get(inst.id, 0)
                if cap <= 0:
                    continue
                alloc = min(left_to_allocate, cap)
                result.append(
                    InvoiceAllocation(
                        id=str(uuid.uuid4()),
                        payment_id=payment.id,
                        installment_id=inst.id,
                        amount_cents=alloc,
                        created_at=now,
                    )
                )
                remaining_by_installment[inst.id] = cap - alloc
                left_to_allocate -= alloc
        return result

    @staticmethod
    def derive_invoice_status(
        net_total_cents: int,
        total_paid_cents: int,
        remaining_cents: int,
        closing_date: date,
        due_date: date,
        as_of_date: date,
    ) -> InvoiceStatus:
        if net_total_cents == 0:
            return InvoiceStatus.CLOSED if as_of_date >= closing_date else InvoiceStatus.OPEN
        if remaining_cents == 0:
            return InvoiceStatus.PAID
        if as_of_date > due_date:
            return InvoiceStatus.OVERDUE
        if total_paid_cents > 0:
            return InvoiceStatus.PARTIALLY_PAID
        return InvoiceStatus.CLOSED if as_of_date >= closing_date else InvoiceStatus.OPEN

    @staticmethod
    def build_invoice_summaries(
        snapshot: FinanceSnapshot,
        as_of_date: date,
    ) -> list[InvoiceSummary]:
        cards_by_id = {c.id: c for c in snapshot.credit_cards}
        purchases_by_id = {p.id: p for p in snapshot.credit_purchases}
        installments_by_invoice: dict[str, list[CreditInstallment]] = defaultdict(list)
        for inst in snapshot.credit_installments:
            installments_by_invoice[inst.invoice_id].append(inst)
        payments_by_invoice: dict[str, list[InvoicePayment]] = defaultdict(list)
        for pay in snapshot.invoice_payments:
            payments_by_invoice[pay.invoice_id].append(pay)
        adjustments_by_invoice: dict[str, list[CreditAdjustment]] = defaultdict(list)
        for adj in snapshot.credit_adjustments:
            adjustments_by_invoice[adj.invoice_id].append(adj)
        allocations_by_installment: dict[str, int] = defaultdict(int)
        for alloc in snapshot.invoice_allocations:
            allocations_by_installment[alloc.installment_id] += alloc.amount_cents

        summaries: list[InvoiceSummary] = []
        for invoice in snapshot.invoices:
            card = cards_by_id.get(invoice.card_id)
            if card is None:
                continue
            raw_installments = sorted(
                installments_by_invoice.get(invoice.id, []),
                key=lambda i: (
                    purchases_by_id[i.purchase_id].date if i.purchase_id in purchases_by_id else date.min,
                    i.purchase_id,
                    i.sequence,
                    i.id,
                ),
            )
            invoice_adjustments = list(adjustments_by_invoice.get(invoice.id, []))
            adj_by_inst = CreditCardEngine._allocate_adjustments_to_invoice_installments(
                raw_installments, invoice_adjustments
            )

            items: list[CreditInstallmentStatus] = []
            for inst in raw_installments:
                purchase = purchases_by_id.get(inst.purchase_id)
                if purchase is None:
                    continue
                ref_cents, disc_cents = adj_by_inst.get(inst.id, (0, 0))
                applied_adj = ref_cents + disc_cents
                net_amount = max(0, inst.amount_cents - applied_adj)
                effective_historical = min(inst.historical_paid_cents, net_amount)
                raw_allocated = allocations_by_installment.get(inst.id, 0)
                effective_allocated = min(raw_allocated, max(0, net_amount - effective_historical))
                remaining = max(0, net_amount - effective_historical - effective_allocated)
                items.append(
                    CreditInstallmentStatus(
                        installment=inst,
                        purchase=purchase,
                        invoice=invoice,
                        adjusted_cents=applied_adj,
                        net_amount_cents=net_amount,
                        allocated_paid_cents=effective_allocated,
                        historical_paid_cents=effective_historical,
                        remaining_cents=remaining,
                        refund_cents=ref_cents,
                        anticipation_discount_cents=disc_cents,
                    )
                )

            payments = sorted(
                payments_by_invoice.get(invoice.id, []),
                key=lambda p: (p.date, p.created_at),
                reverse=True,
            )

            gross_cents = sum(it.installment.amount_cents for it in items)
            refund_cents = sum(it.refund_cents for it in items)
            anticipation_discount_cents = sum(it.anticipation_discount_cents for it in items)
            adjustment_cents = refund_cents + anticipation_discount_cents
            net_total_cents = max(0, gross_cents - adjustment_cents)
            historical_paid_cents = sum(it.historical_paid_cents for it in items)
            cash_paid_cents = sum(p.amount_cents for p in payments)
            total_paid_cents = min(historical_paid_cents + cash_paid_cents, net_total_cents)
            remaining_cents = max(0, net_total_cents - total_paid_cents)
            has_partial = total_paid_cents > 0 and remaining_cents > 0

            status = CreditCardEngine.derive_invoice_status(
                net_total_cents=net_total_cents,
                total_paid_cents=total_paid_cents,
                remaining_cents=remaining_cents,
                closing_date=invoice.closing_date,
                due_date=invoice.due_date,
                as_of_date=as_of_date,
            )

            summaries.append(
                InvoiceSummary(
                    invoice=invoice,
                    card=card,
                    gross_cents=gross_cents,
                    adjustment_cents=adjustment_cents,
                    net_total_cents=net_total_cents,
                    historical_paid_cents=historical_paid_cents,
                    cash_paid_cents=cash_paid_cents,
                    total_paid_cents=total_paid_cents,
                    remaining_cents=remaining_cents,
                    status=status,
                    has_partial_payment=has_partial,
                    items=items,
                    payments=payments,
                    adjustments=invoice_adjustments,
                    refund_cents=refund_cents,
                    anticipation_discount_cents=anticipation_discount_cents,
                )
            )

        return sorted(summaries, key=lambda s: (s.invoice.due_date, s.card.name))

    @staticmethod
    def build_purchase_summaries(
        snapshot: FinanceSnapshot,
        as_of_date: date,
    ) -> list[CreditPurchaseSummary]:
        invoice_summaries = CreditCardEngine.build_invoice_summaries(snapshot, as_of_date)
        items_by_purchase: dict[str, list[CreditInstallmentStatus]] = defaultdict(list)
        for inv in invoice_summaries:
            for item in inv.items:
                items_by_purchase[item.purchase.id].append(item)
        cards_by_id = {c.id: c for c in snapshot.credit_cards}

        result: list[CreditPurchaseSummary] = []
        for purchase in snapshot.credit_purchases:
            card = cards_by_id.get(purchase.card_id)
            if card is None:
                continue
            items = sorted(items_by_purchase.get(purchase.id, []), key=lambda it: it.installment.sequence)
            refund_cents = sum(it.refund_cents for it in items)
            anticipation_discount_cents = sum(it.anticipation_discount_cents for it in items)
            adjustment_cents = refund_cents + anticipation_discount_cents
            net_total_cents = max(0, purchase.total_cents - adjustment_cents)
            paid_cents = min(sum(it.total_paid_cents for it in items), net_total_cents)
            remaining_cents = sum(it.remaining_cents for it in items)
            paid_count = sum(1 for it in items if it.is_paid)
            total_count = purchase.installment_count
            unpaid_by_due = sorted(
                (it for it in items if not it.is_paid),
                key=lambda it: (it.invoice.due_date, it.installment.sequence),
            )
            next_due = unpaid_by_due[0] if unpaid_by_due else None
            has_cash_payments = any(it.allocated_paid_cents > 0 for it in items)
            result.append(
                CreditPurchaseSummary(
                    purchase=purchase,
                    card=card,
                    total_cents=purchase.total_cents,
                    adjustment_cents=adjustment_cents,
                    net_total_cents=net_total_cents,
                    paid_cents=paid_cents,
                    remaining_cents=remaining_cents,
                    paid_installment_count=paid_count,
                    total_installment_count=total_count,
                    monetary_progress_percent=calculate_percentage(paid_cents, net_total_cents),
                    count_progress_percent=calculate_percentage(paid_count, total_count),
                    next_due_installment=next_due,
                    has_cash_payments=has_cash_payments,
                    installments=items,
                    refund_cents=refund_cents,
                    anticipation_discount_cents=anticipation_discount_cents,
                )
            )
        return sorted(result, key=lambda s: (s.purchase.date, s.purchase.created_at), reverse=True)

    @staticmethod
    def build_card_summaries(
        snapshot: FinanceSnapshot,
        as_of_date: date,
    ) -> list[CreditCardSummary]:
        accounts_by_id = {a.id: a for a in snapshot.accounts}
        invoices_by_card: dict[str, list[InvoiceSummary]] = defaultdict(list)
        for inv in CreditCardEngine.build_invoice_summaries(snapshot, as_of_date):
            invoices_by_card[inv.card.id].append(inv)
        current_cycle_default = YearMonth.from_date(as_of_date)

        summaries: list[CreditCardSummary] = []
        for card in snapshot.credit_cards:
            card_invoices = sorted(invoices_by_card.get(card.id, []), key=lambda i: i.invoice.due_date)
            open_debt = sum(i.remaining_cents for i in card_invoices)
            available_limit = (card.limit_cents - open_debt) if card.limit_cents is not None else None
            current_invoice = (
                next(
                    (
                        i
                        for i in card_invoices
                        if i.remaining_cents > 0
                        and i.status in (InvoiceStatus.OVERDUE, InvoiceStatus.CLOSED, InvoiceStatus.PARTIALLY_PAID)
                    ),
                    None,
                )
                or next((i for i in card_invoices if i.invoice.cycle == current_cycle_default), None)
                or next((i for i in card_invoices if i.invoice.due_date >= as_of_date), None)
                or (card_invoices[-1] if card_invoices else None)
            )
            upcoming = [i for i in card_invoices if i.remaining_cents > 0]
            summaries.append(
                CreditCardSummary(
                    card=card,
                    linked_account=accounts_by_id.get(card.account_id),
                    open_debt_cents=open_debt,
                    estimated_available_limit_cents=available_limit,
                    current_invoice=current_invoice,
                    upcoming_invoices=upcoming,
                )
            )
        return summaries

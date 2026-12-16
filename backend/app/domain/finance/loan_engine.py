from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.domain.finance.models import FinanceSnapshot, Loan, LoanAdjustment, LoanInstallment, LoanPayment
from app.domain.money import calculate_percentage, distribute_proportional_cents


class LoanInstallmentState(StrEnum):
    PENDING = "PENDING"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    PAID = "PAID"
    OVERDUE = "OVERDUE"


@dataclass(frozen=True)
class LoanInstallmentSummary:
    installment: LoanInstallment
    loan: Loan
    adjusted_reduction_cents: int
    net_amount_cents: int
    historical_paid_cents: int
    cash_paid_cents: int
    total_paid_cents: int
    remaining_cents: int
    state: LoanInstallmentState
    payments: list[LoanPayment]
    adjustments: list[LoanAdjustment]
    anticipation_discount_cents: int = 0
    other_reduction_cents: int = 0


@dataclass(frozen=True)
class LoanSummary:
    loan: Loan
    total_contracted_cents: int
    total_discounted_cents: int
    net_obligation_cents: int
    historical_paid_cents: int
    cash_paid_cents: int
    total_paid_cents: int
    remaining_cents: int
    paid_installment_count: int
    total_installment_count: int
    monetary_progress_percent: float
    next_due_installment: LoanInstallmentSummary | None
    is_paid_off: bool
    has_overdue: bool
    installments: list[LoanInstallmentSummary]


@dataclass(frozen=True)
class EarlySettlementPlan:
    total_remaining_before_cents: int
    actual_pay_cents: int
    total_discount_cents: int
    per_installment_payment: dict[str, int]
    per_installment_discount: dict[str, int]


@dataclass(frozen=True)
class LoanPartialAnticipationItemPlan:
    installment_id: str
    sequence: int
    due_date: date
    nominal_remaining_cents: int
    paid_cents: int
    discount_cents: int


@dataclass(frozen=True)
class LoanPartialAnticipationPlan:
    loan_id: str
    nominal_total_cents: int
    actual_pay_cents: int
    total_discount_cents: int
    remaining_debt_before_cents: int
    remaining_debt_after_cents: int
    items: list[LoanPartialAnticipationItemPlan]
    per_installment_payment: dict[str, int]
    per_installment_discount: dict[str, int]


class LoanEngine:
    """Exact port of Kotlin LoanEngine."""

    @staticmethod
    def build_loan_summaries(
        snapshot: FinanceSnapshot,
        as_of_date: date,
    ) -> list[LoanSummary]:
        installments_by_loan: dict[str, list[LoanInstallment]] = defaultdict(list)
        for inst in snapshot.loan_installments:
            installments_by_loan[inst.loan_id].append(inst)
        payments_by_inst: dict[str, list[LoanPayment]] = defaultdict(list)
        for pay in snapshot.loan_payments:
            payments_by_inst[pay.installment_id].append(pay)
        adjustments_by_inst: dict[str, list[LoanAdjustment]] = defaultdict(list)
        for adj in snapshot.loan_adjustments:
            adjustments_by_inst[adj.installment_id].append(adj)

        summaries: list[LoanSummary] = []
        for loan in snapshot.loans:
            raw_insts = sorted(installments_by_loan.get(loan.id, []), key=lambda i: i.sequence)
            inst_summaries: list[LoanInstallmentSummary] = []
            for inst in raw_insts:
                payments = sorted(
                    payments_by_inst.get(inst.id, []),
                    key=lambda p: (p.date, p.created_at),
                    reverse=True,
                )
                adjustments = list(adjustments_by_inst.get(inst.id, []))
                raw_ant_disc = sum(a.reduction_cents for a in adjustments if a.anticipation_id is not None)
                raw_other_red = sum(a.reduction_cents for a in adjustments if a.anticipation_id is None)
                ant_disc = min(raw_ant_disc, inst.amount_cents)
                other_red = min(raw_other_red, max(0, inst.amount_cents - ant_disc))
                reduction = ant_disc + other_red
                net_amount = max(0, inst.amount_cents - reduction)
                cash_paid = sum(p.amount_cents for p in payments)
                total_paid = min(inst.historical_paid_cents + cash_paid, net_amount)
                remaining = max(0, net_amount - total_paid)
                if remaining == 0:
                    state = LoanInstallmentState.PAID
                elif as_of_date > inst.due_date:
                    state = LoanInstallmentState.OVERDUE
                elif total_paid > 0:
                    state = LoanInstallmentState.PARTIALLY_PAID
                else:
                    state = LoanInstallmentState.PENDING
                inst_summaries.append(
                    LoanInstallmentSummary(
                        installment=inst,
                        loan=loan,
                        adjusted_reduction_cents=reduction,
                        net_amount_cents=net_amount,
                        historical_paid_cents=inst.historical_paid_cents,
                        cash_paid_cents=cash_paid,
                        total_paid_cents=total_paid,
                        remaining_cents=remaining,
                        state=state,
                        payments=payments,
                        adjustments=adjustments,
                        anticipation_discount_cents=ant_disc,
                        other_reduction_cents=other_red,
                    )
                )

            total_contracted = loan.total_contracted_cents
            total_discounted = sum(i.adjusted_reduction_cents for i in inst_summaries)
            net_obligation = max(0, total_contracted - total_discounted)
            historical_paid = sum(i.historical_paid_cents for i in inst_summaries)
            cash_paid = sum(i.cash_paid_cents for i in inst_summaries)
            total_paid = sum(i.total_paid_cents for i in inst_summaries)
            remaining = sum(i.remaining_cents for i in inst_summaries)
            paid_count = sum(1 for i in inst_summaries if i.remaining_cents == 0)
            next_due = next((i for i in inst_summaries if i.remaining_cents > 0), None)
            has_overdue = any(i.state == LoanInstallmentState.OVERDUE for i in inst_summaries)
            settled_base = max(1, total_contracted)
            settled_value = min(total_paid + total_discounted, total_contracted)

            summaries.append(
                LoanSummary(
                    loan=loan,
                    total_contracted_cents=total_contracted,
                    total_discounted_cents=total_discounted,
                    net_obligation_cents=net_obligation,
                    historical_paid_cents=historical_paid,
                    cash_paid_cents=cash_paid,
                    total_paid_cents=total_paid,
                    remaining_cents=remaining,
                    paid_installment_count=paid_count,
                    total_installment_count=loan.installment_count,
                    monetary_progress_percent=calculate_percentage(settled_value, settled_base),
                    next_due_installment=next_due,
                    is_paid_off=remaining == 0,
                    has_overdue=has_overdue,
                    installments=inst_summaries,
                )
            )

        return sorted(
            summaries,
            key=lambda s: (
                s.is_paid_off,
                s.next_due_installment.installment.due_date if s.next_due_installment else date.max,
            ),
        )

    @staticmethod
    def plan_early_full_settlement(
        summary: LoanSummary,
        actual_pay_cents: int,
    ) -> EarlySettlementPlan:
        pending = sorted(
            (i for i in summary.installments if i.remaining_cents > 0),
            key=lambda i: i.installment.sequence,
        )
        total_remaining = sum(i.remaining_cents for i in pending)
        if total_remaining <= 0:
            raise ValueError("Empréstimo já está quitado.")
        if not (1 <= actual_pay_cents <= total_remaining):
            raise ValueError("Valor de quitação deve ser positivo e não exceder o saldo restante.")

        total_discount = total_remaining - actual_pay_cents
        pay_left = actual_pay_cents
        pay_map: dict[str, int] = {}
        discount_map: dict[str, int] = {}

        for inst in pending:
            pay_for_inst = min(pay_left, inst.remaining_cents)
            discount_for_inst = inst.remaining_cents - pay_for_inst
            if pay_for_inst > 0:
                pay_map[inst.installment.id] = pay_for_inst
            if discount_for_inst > 0:
                discount_map[inst.installment.id] = discount_for_inst
            pay_left -= pay_for_inst

        return EarlySettlementPlan(
            total_remaining_before_cents=total_remaining,
            actual_pay_cents=actual_pay_cents,
            total_discount_cents=total_discount,
            per_installment_payment=pay_map,
            per_installment_discount=discount_map,
        )

    @staticmethod
    def plan_partial_anticipation(
        summary: LoanSummary,
        installment_ids: list[str],
        actual_pay_cents: int,
    ) -> LoanPartialAnticipationPlan:
        """
        Deterministically plans a partial loan installment anticipation using proportional
        integer cent distribution (Hamilton largest-remainder). Never invokes full settlement logic.
        """
        if not installment_ids:
            raise ValueError("Selecione ao menos uma parcela em aberto para antecipar.")
        if len(installment_ids) != len(set(installment_ids)):
            raise ValueError("A seleção contém parcelas duplicadas.")

        by_id = {i.installment.id: i for i in summary.installments}
        selected: list[LoanInstallmentSummary] = []
        for iid in installment_ids:
            inst = by_id.get(iid)
            if inst is None:
                raise ValueError("Parcela não encontrada ou não pertence a este empréstimo.")
            if inst.remaining_cents <= 0:
                raise ValueError(f"A parcela {inst.installment.sequence}/{summary.total_installment_count} já está quitada.")
            selected.append(inst)

        selected.sort(key=lambda i: (i.installment.sequence, i.installment.id))
        nominal_total = sum(i.remaining_cents for i in selected)
        if actual_pay_cents <= 0:
            raise ValueError("O valor efetivamente pago deve ser positivo.")
        if actual_pay_cents > nominal_total:
            raise ValueError(
                "O valor efetivamente pago não pode exceder a soma do saldo pendente das parcelas selecionadas."
            )

        total_discount = nominal_total - actual_pay_cents
        disc_map = distribute_proportional_cents(
            total_discount,
            [(i.installment.id, i.installment.sequence, i.remaining_cents) for i in selected],
        )

        items: list[LoanPartialAnticipationItemPlan] = []
        pay_map: dict[str, int] = {}
        discount_out: dict[str, int] = {}
        for inst in selected:
            iid = inst.installment.id
            disc = disc_map[iid]
            pay = inst.remaining_cents - disc
            assert pay >= 0 and disc >= 0 and pay + disc == inst.remaining_cents
            if pay > 0:
                pay_map[iid] = pay
            if disc > 0:
                discount_out[iid] = disc
            items.append(
                LoanPartialAnticipationItemPlan(
                    installment_id=iid,
                    sequence=inst.installment.sequence,
                    due_date=inst.installment.due_date,
                    nominal_remaining_cents=inst.remaining_cents,
                    paid_cents=pay,
                    discount_cents=disc,
                )
            )

        assert sum(pay_map.values()) == actual_pay_cents
        assert sum(discount_out.values()) == total_discount

        return LoanPartialAnticipationPlan(
            loan_id=summary.loan.id,
            nominal_total_cents=nominal_total,
            actual_pay_cents=actual_pay_cents,
            total_discount_cents=total_discount,
            remaining_debt_before_cents=summary.remaining_cents,
            remaining_debt_after_cents=max(0, summary.remaining_cents - nominal_total),
            items=items,
            per_installment_payment=pay_map,
            per_installment_discount=discount_out,
        )

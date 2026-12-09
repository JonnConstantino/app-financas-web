from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from app.domain.dates import (
    DateRange,
    YearMonth,
    adjust_business_day,
    clamp_day_of_month,
    format_date_br,
    format_year_month_short,
    last_business_day_of_month,
    nth_business_day_of_month,
    rolling_horizon_end,
)
from app.domain.enums import (
    BusinessDayAdjustment,
    CashFlowDirection,
    CategoryType,
    GoalState,
    HolidayCalendar,
    OccurrenceStatus,
    RecurringFrequency,
    RecurringPaymentMethod,
    RecurringScheduleMode,
    TransactionType,
)
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import (
    Account,
    Budget,
    Category,
    FinanceSnapshot,
    Goal,
    GoalReservationEvent,
    RecurringRule,
)
from app.domain.money import calculate_percentage

_GOAL_STATE_ORDINAL: dict[GoalState, int] = {
    GoalState.ACTIVE: 0,
    GoalState.COMPLETED: 1,
    GoalState.ARCHIVED: 2,
}


class BudgetAlertLevel(StrEnum):
    OK = "OK"
    WARNING = "WARNING"
    EXCEEDED = "EXCEEDED"


@dataclass(frozen=True)
class BudgetStatusSummary:
    budget: Budget
    is_inherited_from_previous_month: bool
    category: Category
    year_month: YearMonth
    limit_cents: int
    realized_cents: int
    committed_pending_cents: int
    recurring_planned_cents: int
    total_consumed_cents: int
    remaining_cents: int
    exceeded_cents: int
    usage_percent: float
    alert_level: BudgetAlertLevel


@dataclass(frozen=True)
class ProjectionItem:
    id: str
    title: str
    subtitle: str
    date: date
    signed_amount_cents: int
    is_overdue_assumed_today: bool
    is_virtual_card_cycle: bool
    is_budget_scenario_item: bool
    is_non_income_inflow: bool = False
    is_transfer_item: bool = False
    account_id: str | None = None


@dataclass(frozen=True)
class MonthlyCashflowProjection:
    year_month: YearMonth
    opening_balance_cents: int
    expected_inflows_cents: int
    expected_outflows_cents: int
    budget_scenario_extra_outflow_cents: int
    net_result_cents: int
    closing_balance_cents: int
    lowest_projected_balance_cents: int
    lowest_balance_date: date | None
    has_intra_month_negative_balance: bool
    has_negative_balance_risk: bool
    items: list[ProjectionItem]


@dataclass(frozen=True)
class CashflowProjectionReport:
    horizon_months: int
    account_id: str | None
    include_budget_scenario: bool
    starting_real_balance_cents: int
    overdue_included_count: int
    overdue_net_cents: int
    months: list[MonthlyCashflowProjection]
    has_any_negative_balance: bool


@dataclass(frozen=True)
class GoalAccountAllocation:
    account: Account
    reserved_cents: int


@dataclass(frozen=True)
class GoalSummary:
    goal: Goal
    total_reserved_cents: int
    remaining_to_target_cents: int
    progress_percent: float
    allocations_by_account: list[GoalAccountAllocation]
    recent_events: list[GoalReservationEvent]


@dataclass(frozen=True)
class TransferReservationCollision:
    from_account_balance_cents: int
    from_account_reserved_cents: int
    from_account_free_balance_cents: int
    transfer_amount_cents: int
    shortage_in_free_balance_cents: int
    affected_goal_allocations: list[tuple[Goal, int]]


@dataclass(frozen=True)
class _ResolvedPlannedRecurrence:
    id: str
    rule: RecurringRule
    planned_date: date
    effective_date: date
    impact_date: date
    amount_cents: int
    description: str
    is_virtual_card_cycle: bool
    virtual_cycle: YearMonth | None


def _minus_months_date(d: date, months: int) -> date:
    ym = YearMonth.from_date(d).plus_months(-months)
    return clamp_day_of_month(ym, d.day)


class PlanningEngine:
    """Exact port of Kotlin PlanningEngine (post-REVIEW_REPORT.md) with business-day calendar support."""

    MAX_WINDOW_OCCURRENCES = 100_000
    DEFAULT_HORIZON_MONTHS = 12
    MAX_MATERIALIZED_OCCURRENCES = 1_500

    @staticmethod
    def compute_effective_date(rule: RecurringRule, planned_date: date) -> date:
        if rule.schedule_mode != RecurringScheduleMode.FIXED_DAY:
            return planned_date
        return adjust_business_day(planned_date, rule.business_day_adjustment, rule.holiday_calendar)

    @staticmethod
    def compute_generation_horizon_end(
        rule: RecurringRule,
        today: date,
        horizon_months: int = DEFAULT_HORIZON_MONTHS,
    ) -> date:
        base_end = rolling_horizon_end(today, horizon_months)
        if rule.start_date > base_end:
            base_end = rolling_horizon_end(rule.start_date, horizon_months)
        if rule.end_date is not None and rule.end_date < base_end:
            return rule.end_date
        return base_end

    @staticmethod
    def generate_planned_occurrences_in_range(
        rule: RecurringRule,
        range_start: date,
        range_end: date,
        *,
        max_occurrences: int | None = None,
    ) -> list[tuple[date, date]]:
        """
        Generates deterministic `(planned_date, effective_date)` pairs in `[range_start, range_end]`.
        - FIXED_DAY: anchors on `rule.start_date` with `clamp_day_of_month`, then applies `business_day_adjustment`
          to derive `effective_date` (keeping `planned_date` stable as the unique schedule key).
        - NTH_BUSINESS_DAY / LAST_BUSINESS_DAY (MONTHLY or YEARLY): computes the target month's
          exact business day using `rule.holiday_calendar`; both `planned_date` and `effective_date`
          equal that business day.
        """
        eff_start = rule.start_date if rule.start_date > range_start else range_start
        eff_end = rule.end_date if (rule.end_date is not None and rule.end_date < range_end) else range_end
        if eff_end < eff_start:
            return []

        interval = max(1, rule.interval_value)
        is_business_day_mode = (
            rule.schedule_mode in (RecurringScheduleMode.NTH_BUSINESS_DAY, RecurringScheduleMode.LAST_BUSINESS_DAY)
            and rule.frequency in (RecurringFrequency.MONTHLY, RecurringFrequency.YEARLY)
        )

        if rule.frequency == RecurringFrequency.CUSTOM_DAYS:
            days = (eff_start - rule.start_date).days
            step = max(0, days // interval)
        elif rule.frequency == RecurringFrequency.WEEKLY:
            days = (eff_start - rule.start_date).days
            step = max(0, days // (7 * interval))
        elif rule.frequency == RecurringFrequency.MONTHLY:
            start_ym = YearMonth.from_date(rule.start_date)
            eff_ym = YearMonth.from_date(eff_start)
            months = (eff_ym.year - start_ym.year) * 12 + (eff_ym.month - start_ym.month)
            step = max(0, (months // interval) - 1)
        else:  # YEARLY
            years = eff_start.year - rule.start_date.year
            step = max(0, (years // interval) - 1)

        def date_at_step(k: int) -> date:
            if is_business_day_mode:
                if rule.frequency == RecurringFrequency.MONTHLY:
                    target_ym = YearMonth.from_date(rule.start_date).plus_months(k * interval)
                else:  # YEARLY
                    target_ym = YearMonth(rule.start_date.year + (k * interval), rule.start_date.month)
                if rule.schedule_mode == RecurringScheduleMode.LAST_BUSINESS_DAY:
                    return last_business_day_of_month(target_ym, rule.holiday_calendar)
                return nth_business_day_of_month(target_ym, rule.business_day_index or 1, rule.holiday_calendar)

            if rule.frequency == RecurringFrequency.WEEKLY:
                return rule.start_date + timedelta(weeks=k * interval)
            if rule.frequency == RecurringFrequency.MONTHLY:
                target_ym = YearMonth.from_date(rule.start_date).plus_months(k * interval)
                return clamp_day_of_month(target_ym, rule.start_date.day)
            if rule.frequency == RecurringFrequency.YEARLY:
                target_year = rule.start_date.year + (k * interval)
                target_ym = YearMonth(target_year, rule.start_date.month)
                return clamp_day_of_month(target_ym, rule.start_date.day)
            return rule.start_date + timedelta(days=k * interval)

        limit = max_occurrences if max_occurrences is not None else PlanningEngine.MAX_WINDOW_OCCURRENCES
        pairs: list[tuple[date, date]] = []
        safety = 0
        while safety < limit:
            planned = date_at_step(step)
            if planned > eff_end:
                break
            if planned >= eff_start:
                effective = planned if is_business_day_mode else PlanningEngine.compute_effective_date(rule, planned)
                pairs.append((planned, effective))
                safety += 1
            step += 1
        return pairs

    @staticmethod
    def generate_planned_dates_in_range(
        rule: RecurringRule,
        range_start: date,
        range_end: date,
    ) -> list[date]:
        return [
            planned
            for planned, _effective in PlanningEngine.generate_planned_occurrences_in_range(
                rule, range_start, range_end
            )
        ]

    @staticmethod
    def generate_planned_dates(rule: RecurringRule, horizon_end: date) -> list[date]:
        return PlanningEngine.generate_planned_dates_in_range(rule, rule.start_date, horizon_end)

    @staticmethod
    def _resolve_active_planned_recurrences(
        snapshot: FinanceSnapshot,
        virtual_start: date,
        virtual_end: date,
    ) -> list[_ResolvedPlannedRecurrence]:
        cards_by_id = {c.id: c for c in snapshot.credit_cards}
        rules_by_id = {r.id: r for r in snapshot.recurring_rules}
        persisted_keys = {(o.rule_id, o.planned_date) for o in snapshot.recurring_occurrences}
        result: list[_ResolvedPlannedRecurrence] = []
        seen_keys: set[tuple[str, date]] = set()

        def to_resolved(
            occ_id: str,
            rule: RecurringRule,
            planned_date: date,
            occ_date: date,
            amount_cents: int,
            description: str,
        ) -> _ResolvedPlannedRecurrence | None:
            if rule.payment_method == RecurringPaymentMethod.CREDIT_CARD:
                card = cards_by_id.get(rule.card_id) if rule.card_id else None
                if card is None:
                    return None
                window = CreditCardEngine.determine_default_first_cycle(
                    purchase_date=occ_date,
                    closing_day=card.closing_day,
                    due_day=card.due_day,
                )
                return _ResolvedPlannedRecurrence(
                    id=occ_id,
                    rule=rule,
                    planned_date=planned_date,
                    effective_date=occ_date,
                    impact_date=window.due_date,
                    amount_cents=amount_cents,
                    description=description,
                    is_virtual_card_cycle=True,
                    virtual_cycle=window.cycle,
                )
            return _ResolvedPlannedRecurrence(
                id=occ_id,
                rule=rule,
                planned_date=planned_date,
                effective_date=occ_date,
                impact_date=occ_date,
                amount_cents=amount_cents,
                description=description,
                is_virtual_card_cycle=False,
                virtual_cycle=None,
            )

        for occ in snapshot.recurring_occurrences:
            if occ.status != OccurrenceStatus.PLANNED:
                continue
            rule = rules_by_id.get(occ.rule_id)
            if rule is None or not rule.active:
                continue
            seen_keys.add((occ.rule_id, occ.planned_date))
            resolved = to_resolved(
                occ_id=occ.id,
                rule=rule,
                planned_date=occ.planned_date,
                occ_date=occ.effective_date,
                amount_cents=occ.planned_amount_cents,
                description=occ.override_description or rule.description,
            )
            if resolved is not None:
                result.append(resolved)

        for rule in snapshot.recurring_rules:
            if not rule.active:
                continue
            for planned_date, effective_date in PlanningEngine.generate_planned_occurrences_in_range(
                rule, virtual_start, virtual_end
            ):
                key = (rule.id, planned_date)
                if key in persisted_keys or key in seen_keys:
                    continue
                seen_keys.add(key)
                resolved = to_resolved(
                    occ_id=f"virt_{rule.id}_{planned_date.isoformat()}",
                    rule=rule,
                    planned_date=planned_date,
                    occ_date=effective_date,
                    amount_cents=rule.expected_amount_cents,
                    description=rule.description,
                )
                if resolved is not None:
                    result.append(resolved)

        return result

    @staticmethod
    def compute_monthly_budgets(
        snapshot: FinanceSnapshot,
        year_month: YearMonth,
        as_of_date: date,
    ) -> list[BudgetStatusSummary]:
        month_range = DateRange(year_month.at_day(1), year_month.at_end_of_month())
        categories_by_id = {c.id: c for c in snapshot.categories}

        budgets_by_cat: dict[str, list[Budget]] = defaultdict(list)
        for b in snapshot.budgets:
            budgets_by_cat[b.category_id].append(b)

        effective_budgets: list[tuple[Budget, bool]] = []
        for cat_budgets in budgets_by_cat.values():
            exact = next((b for b in cat_budgets if b.year_month == year_month), None)
            if exact is not None:
                effective_budgets.append((exact, False))
            else:
                earlier = [b for b in cat_budgets if b.year_month < year_month and b.repeat_following_months]
                if earlier:
                    inherited = max(earlier, key=lambda b: b.year_month)
                    effective_budgets.append((inherited, True))

        invoice_summaries = CreditCardEngine.build_invoice_summaries(snapshot, as_of_date)
        realized_by_cat: dict[str, int] = defaultdict(int)
        committed_pending_by_cat: dict[str, int] = defaultdict(int)
        recurring_planned_by_cat: dict[str, int] = defaultdict(int)

        for tx in snapshot.transactions:
            if tx.type != TransactionType.DIRECT_EXPENSE:
                continue
            if not month_range.contains(tx.date) or tx.category_id is None:
                continue
            if tx.date > as_of_date:
                committed_pending_by_cat[tx.category_id] += tx.amount_cents
            else:
                realized_by_cat[tx.category_id] += tx.amount_cents

        for inv in invoice_summaries:
            if not month_range.contains(inv.invoice.due_date):
                continue
            for item in inv.items:
                if item.net_amount_cents <= 0:
                    continue
                cat_id = item.purchase.category_id
                realized_by_cat[cat_id] += item.total_paid_cents
                committed_pending_by_cat[cat_id] += item.remaining_cents

        lookback_start = _minus_months_date(month_range.start, 2)
        planned_recs = PlanningEngine._resolve_active_planned_recurrences(snapshot, lookback_start, month_range.end)
        for rec in planned_recs:
            if rec.rule.type != CategoryType.EXPENSE:
                continue
            if not month_range.contains(rec.impact_date):
                continue
            recurring_planned_by_cat[rec.rule.category_id] += rec.amount_cents

        summaries: list[BudgetStatusSummary] = []
        for budget, is_inherited in effective_budgets:
            category = categories_by_id.get(budget.category_id)
            if category is None:
                continue
            realized = realized_by_cat.get(category.id, 0)
            committed_pending = committed_pending_by_cat.get(category.id, 0)
            recurring_planned = recurring_planned_by_cat.get(category.id, 0)
            total_consumed = realized + committed_pending
            remaining = max(0, budget.limit_cents - total_consumed)
            exceeded = max(0, total_consumed - budget.limit_cents)
            usage_pct = calculate_percentage(total_consumed, budget.limit_cents)

            if budget.limit_cents <= 0:
                level = BudgetAlertLevel.OK
            elif total_consumed > budget.limit_cents or usage_pct >= budget.exceeded_threshold_percent:
                level = BudgetAlertLevel.EXCEEDED
            elif usage_pct >= budget.warning_threshold_percent:
                level = BudgetAlertLevel.WARNING
            else:
                level = BudgetAlertLevel.OK

            summaries.append(
                BudgetStatusSummary(
                    budget=budget,
                    is_inherited_from_previous_month=is_inherited,
                    category=category,
                    year_month=year_month,
                    limit_cents=budget.limit_cents,
                    realized_cents=realized,
                    committed_pending_cents=committed_pending,
                    recurring_planned_cents=recurring_planned,
                    total_consumed_cents=total_consumed,
                    remaining_cents=remaining,
                    exceeded_cents=exceeded,
                    usage_percent=usage_pct,
                    alert_level=level,
                )
            )
        return sorted(summaries, key=lambda s: (-s.usage_percent, s.category.name))

    @staticmethod
    def compute_cashflow_projection(
        snapshot: FinanceSnapshot,
        as_of_date: date,
        horizon_months: int,
        account_id: str | None = None,
        include_budget_scenario: bool = False,
    ) -> CashflowProjectionReport:
        safe_horizon = max(1, min(horizon_months, 12))
        start_ym = YearMonth.from_date(as_of_date)
        end_ym = start_ym.plus_months(safe_horizon - 1)
        horizon_end = end_ym.at_end_of_month()

        consolidated = AccountBalanceEngine.compute_consolidated(snapshot, as_of_date)
        if account_id is None:
            starting_balance = consolidated.total_balance_cents
        else:
            acc_sum = next((s for s in consolidated.account_summaries if s.account.id == account_id), None)
            starting_balance = acc_sum.current_balance_cents if acc_sum else 0

        items_by_month: dict[YearMonth, list[ProjectionItem]] = defaultdict(list)
        overdue_count = 0
        overdue_net = 0

        def place_item(item: ProjectionItem) -> None:
            nonlocal overdue_count, overdue_net
            target_ym = YearMonth.from_date(item.date)
            if target_ym < start_ym or target_ym > end_ym:
                return
            items_by_month[target_ym].append(item)
            if item.is_overdue_assumed_today:
                overdue_count += 1
                overdue_net += item.signed_amount_cents

        accounts_by_id = {a.id: a for a in snapshot.accounts}

        # 0. Future-dated account openings & future-dated ledger transactions
        for acc in snapshot.accounts:
            if as_of_date < acc.opening_date <= horizon_end:
                if account_id is None or acc.id == account_id:
                    if acc.opening_balance_cents != 0:
                        place_item(
                            ProjectionItem(
                                id=f"proj_open_{acc.id}",
                                title=f"Abertura {acc.name}",
                                subtitle=f"Saldo inicial em {format_date_br(acc.opening_date)}",
                                date=acc.opening_date,
                                signed_amount_cents=acc.opening_balance_cents,
                                is_overdue_assumed_today=False,
                                is_virtual_card_cycle=False,
                                is_budget_scenario_item=False,
                                is_non_income_inflow=True,
                                account_id=acc.id,
                            )
                        )

        for tx in snapshot.transactions:
            if tx.date <= as_of_date or tx.date > horizon_end:
                continue
            acc = accounts_by_id.get(tx.account_id)
            if acc is None or tx.date < acc.opening_date:
                continue
            if account_id is not None and tx.account_id != account_id:
                continue
            is_transfer = tx.type in (TransactionType.TRANSFER_IN, TransactionType.TRANSFER_OUT)
            if is_transfer and account_id is None:
                continue
            signed = tx.amount_cents if tx.direction == CashFlowDirection.IN else -tx.amount_cents
            is_non_income_inflow = signed > 0 and tx.type != TransactionType.RECEIPT
            if is_transfer:
                subtitle = "Transferência prevista"
            elif tx.type == TransactionType.LOAN_DISBURSEMENT:
                subtitle = "Entrada de empréstimo (não é receita)"
            elif tx.type == TransactionType.BALANCE_ADJUSTMENT:
                subtitle = "Ajuste previsto"
            elif tx.type in (TransactionType.INVOICE_PAYMENT, TransactionType.LOAN_PAYMENT):
                subtitle = "Pagamento agendado"
            else:
                subtitle = "Lançamento futuro agendado"
            place_item(
                ProjectionItem(
                    id=f"proj_tx_{tx.id}",
                    title=tx.description,
                    subtitle=subtitle,
                    date=tx.date,
                    signed_amount_cents=signed,
                    is_overdue_assumed_today=False,
                    is_virtual_card_cycle=False,
                    is_budget_scenario_item=False,
                    is_non_income_inflow=is_non_income_inflow,
                    is_transfer_item=is_transfer,
                    account_id=tx.account_id,
                )
            )

        # 1. Unpaid credit card invoices
        for inv in CreditCardEngine.build_invoice_summaries(snapshot, as_of_date):
            if inv.remaining_cents <= 0:
                continue
            payer_acc_id = inv.card.account_id
            if account_id is not None and payer_acc_id != account_id:
                continue
            is_overdue = inv.invoice.due_date < as_of_date
            eff_date = as_of_date if is_overdue else inv.invoice.due_date
            if eff_date > horizon_end:
                continue
            place_item(
                ProjectionItem(
                    id=f"proj_inv_{inv.invoice.id}",
                    title=f"Fatura {inv.card.name}",
                    subtitle=(
                        "Fatura vencida (premissa: pagamento hoje)"
                        if is_overdue
                        else f"Vencimento {format_date_br(inv.invoice.due_date)}"
                    ),
                    date=eff_date,
                    signed_amount_cents=-inv.remaining_cents,
                    is_overdue_assumed_today=is_overdue,
                    is_virtual_card_cycle=False,
                    is_budget_scenario_item=False,
                    account_id=payer_acc_id,
                )
            )

        # 2. Unpaid loan installments
        for loan in LoanEngine.build_loan_summaries(snapshot, as_of_date):
            payer_acc_id = loan.loan.default_payer_account_id or loan.loan.received_account_id
            if account_id is not None and payer_acc_id != account_id:
                continue
            for inst in loan.installments:
                if inst.remaining_cents <= 0:
                    continue
                is_overdue = inst.installment.due_date < as_of_date
                eff_date = as_of_date if is_overdue else inst.installment.due_date
                if eff_date > horizon_end:
                    continue
                place_item(
                    ProjectionItem(
                        id=f"proj_loan_{inst.installment.id}",
                        title=f"{loan.loan.name} ({inst.installment.sequence}/{loan.loan.installment_count})",
                        subtitle=(
                            "Parcela vencida (premissa: pagamento hoje)"
                            if is_overdue
                            else f"Vencimento {format_date_br(inst.installment.due_date)}"
                        ),
                        date=eff_date,
                        signed_amount_cents=-inst.remaining_cents,
                        is_overdue_assumed_today=is_overdue,
                        is_virtual_card_cycle=False,
                        is_budget_scenario_item=False,
                        account_id=payer_acc_id,
                    )
                )

        # 3. Unconfirmed recurring occurrences
        cards_by_id = {c.id: c for c in snapshot.credit_cards}
        planned_recs = PlanningEngine._resolve_active_planned_recurrences(
            snapshot=snapshot,
            virtual_start=_minus_months_date(as_of_date, 2),
            virtual_end=horizon_end,
        )
        for rec in planned_recs:
            rule = rec.rule
            if rec.is_virtual_card_cycle:
                card = cards_by_id.get(rule.card_id) if rule.card_id else None
                if card is None:
                    continue
                payer_acc_id = card.account_id
                if account_id is not None and payer_acc_id != account_id:
                    continue
                is_overdue = rec.impact_date < as_of_date
                cash_date = as_of_date if is_overdue else rec.impact_date
                if cash_date > horizon_end:
                    continue
                assert rec.virtual_cycle is not None
                place_item(
                    ProjectionItem(
                        id=f"proj_rec_card_{rec.id}",
                        title=f"{rec.description} (cartão {card.name})",
                        subtitle=f"Previsão virtual de fatura {format_year_month_short(rec.virtual_cycle)}",
                        date=cash_date,
                        signed_amount_cents=-rec.amount_cents,
                        is_overdue_assumed_today=is_overdue,
                        is_virtual_card_cycle=True,
                        is_budget_scenario_item=False,
                        account_id=payer_acc_id,
                    )
                )
            else:
                if account_id is not None and rule.account_id != account_id:
                    continue
                is_overdue = rec.impact_date < as_of_date
                cash_date = as_of_date if is_overdue else rec.impact_date
                if cash_date > horizon_end:
                    continue
                signed = rec.amount_cents if rule.type == CategoryType.INCOME else -rec.amount_cents
                place_item(
                    ProjectionItem(
                        id=f"proj_rec_{rec.id}",
                        title=rec.description,
                        subtitle="Recorrência atrasada (premissa: hoje)" if is_overdue else "Recorrência prevista",
                        date=cash_date,
                        signed_amount_cents=signed,
                        is_overdue_assumed_today=is_overdue,
                        is_virtual_card_cycle=False,
                        is_budget_scenario_item=False,
                        account_id=rule.account_id,
                    )
                )

        months: list[MonthlyCashflowProjection] = []
        running_balance = starting_balance

        for i in range(safe_horizon):
            ym = start_ym.plus_months(i)
            month_items = list(items_by_month.get(ym, []))
            budget_extra_outflow = 0

            if include_budget_scenario and account_id is None:
                for b in PlanningEngine.compute_monthly_budgets(snapshot, ym, as_of_date):
                    already = b.realized_cents + b.committed_pending_cents + b.recurring_planned_cents
                    uncommitted = max(0, b.limit_cents - already)
                    if uncommitted > 0:
                        budget_extra_outflow += uncommitted
                        month_items.append(
                            ProjectionItem(
                                id=f"proj_budget_{b.category.id}_{ym}",
                                title=f"Saldo de orçamento: {b.category.name}",
                                subtitle="Cenário de orçamento ainda não comprometido",
                                date=ym.at_end_of_month(),
                                signed_amount_cents=-uncommitted,
                                is_overdue_assumed_today=False,
                                is_virtual_card_cycle=False,
                                is_budget_scenario_item=True,
                                account_id=None,
                            )
                        )

            month_items.sort(key=lambda it: (it.date, it.is_budget_scenario_item, it.title))
            inflows = sum(it.signed_amount_cents for it in month_items if it.signed_amount_cents > 0)
            committed_outflows = sum(
                -it.signed_amount_cents
                for it in month_items
                if it.signed_amount_cents < 0 and not it.is_budget_scenario_item
            )
            total_outflows = committed_outflows + budget_extra_outflow
            net = inflows - total_outflows
            closing = running_balance + net

            # Daily balance simulation to detect intra-month temporary negative dips
            daily_balance = running_balance
            lowest_balance = running_balance
            lowest_date: date | None = ym.at_day(1) if running_balance < 0 else None

            items_by_date: dict[date, list[ProjectionItem]] = defaultdict(list)
            for it in month_items:
                items_by_date[it.date].append(it)
            for d in sorted(items_by_date.keys()):
                daily_balance += sum(it.signed_amount_cents for it in items_by_date[d])
                if daily_balance < lowest_balance:
                    lowest_balance = daily_balance
                    lowest_date = d

            intra_month_negative = lowest_balance < 0 and closing >= 0
            negative_risk = closing < 0 or lowest_balance < 0

            months.append(
                MonthlyCashflowProjection(
                    year_month=ym,
                    opening_balance_cents=running_balance,
                    expected_inflows_cents=inflows,
                    expected_outflows_cents=committed_outflows,
                    budget_scenario_extra_outflow_cents=budget_extra_outflow,
                    net_result_cents=net,
                    closing_balance_cents=closing,
                    lowest_projected_balance_cents=lowest_balance,
                    lowest_balance_date=lowest_date,
                    has_intra_month_negative_balance=intra_month_negative,
                    has_negative_balance_risk=negative_risk,
                    items=month_items,
                )
            )
            running_balance = closing

        return CashflowProjectionReport(
            horizon_months=safe_horizon,
            account_id=account_id,
            include_budget_scenario=include_budget_scenario,
            starting_real_balance_cents=starting_balance,
            overdue_included_count=overdue_count,
            overdue_net_cents=overdue_net,
            months=months,
            has_any_negative_balance=any(m.has_negative_balance_risk for m in months),
        )

    @staticmethod
    def compute_goal_summaries(
        snapshot: FinanceSnapshot,
        as_of_date: date | None = None,
    ) -> list[GoalSummary]:
        accounts_by_id = {a.id: a for a in snapshot.accounts}
        events_by_goal: dict[str, list[GoalReservationEvent]] = defaultdict(list)
        for ev in snapshot.goal_reservation_events:
            if as_of_date is None or ev.date <= as_of_date:
                events_by_goal[ev.goal_id].append(ev)

        summaries: list[GoalSummary] = []
        for goal in snapshot.goals:
            events = sorted(
                events_by_goal.get(goal.id, []),
                key=lambda e: (e.date, e.created_at),
                reverse=True,
            )
            by_acc_map: dict[str, list[GoalReservationEvent]] = defaultdict(list)
            for ev in events:
                by_acc_map[ev.account_id].append(ev)

            by_account: list[GoalAccountAllocation] = []
            for acc_id, acc_events in by_acc_map.items():
                acc = accounts_by_id.get(acc_id)
                if acc is None:
                    continue
                if as_of_date is not None and as_of_date < acc.opening_date:
                    continue
                net = sum(e.signed_amount_cents for e in acc_events)
                if net > 0:
                    by_account.append(GoalAccountAllocation(account=acc, reserved_cents=net))
            by_account.sort(key=lambda a: -a.reserved_cents)

            total_reserved = sum(a.reserved_cents for a in by_account)
            remaining = max(0, goal.target_cents - total_reserved)
            pct = calculate_percentage(total_reserved, goal.target_cents)

            summaries.append(
                GoalSummary(
                    goal=goal,
                    total_reserved_cents=total_reserved,
                    remaining_to_target_cents=remaining,
                    progress_percent=pct,
                    allocations_by_account=by_account,
                    recent_events=events,
                )
            )
        return sorted(
            summaries,
            key=lambda s: (_GOAL_STATE_ORDINAL[s.goal.state], s.goal.deadline or date.max, s.goal.name),
        )

    @staticmethod
    def check_transfer_reservation_collision(
        snapshot: FinanceSnapshot,
        from_account_id: str,
        transfer_amount_cents: int,
        as_of_date: date,
    ) -> TransferReservationCollision | None:
        account = next((a for a in snapshot.accounts if a.id == from_account_id), None)
        if account is None:
            return None
        balance = AccountBalanceEngine.compute_account_balance(account, snapshot, as_of_date)
        reserved = AccountBalanceEngine.compute_reserved_for_account(from_account_id, snapshot, as_of_date)
        free = balance - reserved
        if reserved <= 0 or transfer_amount_cents <= free:
            return None

        shortage = transfer_amount_cents - max(0, free)
        goals_by_id = {g.id: g for g in snapshot.goals}
        by_goal: dict[str, int] = defaultdict(int)
        for ev in snapshot.goal_reservation_events:
            if ev.account_id == from_account_id and ev.date <= as_of_date:
                by_goal[ev.goal_id] += ev.signed_amount_cents

        affected = sorted(
            ((goals_by_id[gid], net) for gid, net in by_goal.items() if net > 0 and gid in goals_by_id),
            key=lambda pair: -pair[1],
        )
        return TransferReservationCollision(
            from_account_balance_cents=balance,
            from_account_reserved_cents=reserved,
            from_account_free_balance_cents=free,
            transfer_amount_cents=transfer_amount_cents,
            shortage_in_free_balance_cents=shortage,
            affected_goal_allocations=affected,
        )

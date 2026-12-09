from __future__ import annotations

import json
from datetime import date, datetime, timezone

from app.domain.dates import YearMonth
from app.domain.enums import (
    AccountType,
    CashFlowDirection,
    CategoryType,
    GoalState,
    OccurrenceStatus,
    RecurringFrequency,
    RecurringPaymentMethod,
    ReminderType,
    TransactionType,
)
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.models import (
    Account,
    Budget,
    Category,
    CreditCard,
    CreditInstallment,
    CreditPurchase,
    FinanceSnapshot,
    Goal,
    GoalReservationEvent,
    Invoice,
    InvoiceAllocation,
    InvoicePayment,
    Loan,
    LoanInstallment,
    LoanPayment,
    RecurringOccurrence,
    RecurringRule,
    Transaction,
    Transfer,
)
from app.domain.finance.planning_engine import BudgetAlertLevel, PlanningEngine
from app.domain.finance.reminder_evaluator import ReminderEvaluator
from tests.conftest import REPO_ROOT

NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
ACC = Account("acc1", "Conta Principal", AccountType.BANK, 100_000, date(2026, 1, 1), 0xFF0D6E5B, "account_balance", False, NOW, NOW)
CAT_EXP = Category("cat1", CategoryType.EXPENSE, "Mercado", 0xFF16A34A, "shopping_cart", False, NOW, NOW)

FIXTURES = {
    s["id"]: s
    for s in json.loads((REPO_ROOT / "contracts" / "fixtures" / "financial_parity_v1.json").read_text(encoding="utf-8"))[
        "financialScenarios"
    ]
}


def test_monthly_recurrence_day_31_no_drift() -> None:
    rule = RecurringRule(
        "r1", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Aluguel", 150_000,
        CAT_EXP.id, None, ACC.id, None, RecurringFrequency.MONTHLY, 1, date(2026, 1, 31), None, True, None, NOW, NOW,
    )
    dates = PlanningEngine.generate_planned_dates(rule, date(2026, 5, 31))
    assert dates == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)]


def test_budget_exceeded_and_inherits_forward() -> None:
    budget = Budget("b1", CAT_EXP.id, YearMonth(2026, 11), 30_000, 80, 100, True, NOW, NOW)
    tx = Transaction("tx1", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Compras", 35_000, CAT_EXP.id, None, date(2026, 12, 5), None, None, ACC.id, None, None, NOW, NOW)
    snap = FinanceSnapshot(accounts=(ACC,), categories=(CAT_EXP,), transactions=(tx,), budgets=(budget,))
    dec_budgets = PlanningEngine.compute_monthly_budgets(snap, YearMonth(2026, 12), date(2026, 12, 10))
    assert len(dec_budgets) == 1
    st = dec_budgets[0]
    assert st.is_inherited_from_previous_month is True
    assert st.total_consumed_cents == 35_000
    assert st.remaining_cents == 0
    assert st.exceeded_cents == 5_000
    assert st.alert_level == BudgetAlertLevel.EXCEEDED


def test_goal_reservation_and_transfer_collision() -> None:
    goal = Goal("g1", "Reserva de emergência", 200_000, None, 0xFF0891B2, "savings", GoalState.ACTIVE, None, NOW, NOW)
    ev = GoalReservationEvent("e1", goal.id, ACC.id, 30_000, date(2026, 12, 2), "Aporte", None, NOW)
    snap = FinanceSnapshot(accounts=(ACC,), goals=(goal,), goal_reservation_events=(ev,))
    cons = AccountBalanceEngine.compute_consolidated(snap, date(2026, 12, 8))
    assert cons.total_balance_cents == 100_000
    assert cons.total_reserved_cents == 30_000
    assert cons.total_free_balance_cents == 70_000

    collision = PlanningEngine.check_transfer_reservation_collision(snap, ACC.id, 80_000, date(2026, 12, 8))
    assert collision is not None
    assert collision.shortage_in_free_balance_cents == 10_000


def test_projection_excludes_paid_invoice_and_projects_virtual_card_cycle() -> None:
    today = date(2026, 12, 8)
    card = CreditCard("c1", ACC.id, "Visa", 500_000, 5, 15, 0xFF2563EB, False, NOW, NOW)
    inv_paid = Invoice("inv1", card.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    p1 = CreditPurchase("p1", card.id, CAT_EXP.id, "Compra", None, 20_000, date(2026, 12, 1), None, 1, YearMonth(2026, 12), 0, None, NOW, NOW)
    ci1 = CreditInstallment("ci1", p1.id, inv_paid.id, 1, 20_000, 0, NOW, NOW)
    pay_tx = Transaction("ptx1", TransactionType.INVOICE_PAYMENT, CashFlowDirection.OUT, "Pgto", 20_000, None, None, date(2026, 12, 7), None, None, ACC.id, "INVOICE_PAYMENT", "ip1", NOW, NOW)
    inv_pay = InvoicePayment("ip1", inv_paid.id, ACC.id, 20_000, date(2026, 12, 7), None, pay_tx.id, None, NOW, NOW)
    alloc = InvoiceAllocation("al1", inv_pay.id, ci1.id, 20_000, NOW)
    card_rule = RecurringRule("rr1", CategoryType.EXPENSE, RecurringPaymentMethod.CREDIT_CARD, "Streaming", 5_000, CAT_EXP.id, None, None, card.id, RecurringFrequency.MONTHLY, 1, date(2026, 12, 10), None, True, None, NOW, NOW)

    snap = FinanceSnapshot(
        accounts=(ACC,), credit_cards=(card,), categories=(CAT_EXP,), transactions=(pay_tx,),
        credit_purchases=(p1,), invoices=(inv_paid,), credit_installments=(ci1,),
        invoice_payments=(inv_pay,), invoice_allocations=(alloc,), recurring_rules=(card_rule,),
    )
    proj = PlanningEngine.compute_cashflow_projection(snap, today, horizon_months=2)
    assert proj.starting_real_balance_cents == 80_000
    assert proj.months[0].expected_outflows_cents == 0
    assert proj.months[0].closing_balance_cents == 80_000
    assert proj.months[1].expected_outflows_cents == 5_000
    assert any(it.is_virtual_card_cycle for it in proj.months[1].items)
    assert proj.months[1].closing_balance_cents == 75_000


def test_reminder_evaluator_deterministic_dedup_keys() -> None:
    today = date(2026, 12, 8)
    loan = Loan("l1", "Banco", "Financiamento", 50_000, 50_000, 0, date(2026, 11, 1), None, None, ACC.id, 1, 0, True, None, None, NOW, NOW)
    li = LoanInstallment("li1", loan.id, 1, date(2026, 12, 10), 50_000, 0, NOW, NOW)
    snap = FinanceSnapshot(accounts=(ACC,), loans=(loan,), loan_installments=(li,))
    run1 = ReminderEvaluator.evaluate(snap, today, None, 14)
    run2 = ReminderEvaluator.evaluate(snap, today, None, 14)
    assert [r.dedup_key for r in run1] == [r.dedup_key for r in run2]
    assert any(r.type == ReminderType.LOAN_DUE for r in run1)


def test_historical_opening_date_and_reservations() -> None:
    exp = FIXTURES["historical_opening_date_and_reservations"]["expected"]
    mid_acc = Account("acc_mid", "Conta Nova", AccountType.BANK, 100_000, date(2026, 6, 1), 0xFF0D6E5B, "account_balance", False, NOW, NOW)
    goal = Goal("g_hist", "Meta", 100_000, None, 0xFF2563EB, "savings", GoalState.ACTIVE, None, NOW, NOW)
    ev1 = GoalReservationEvent("ev1", goal.id, mid_acc.id, 30_000, date(2026, 6, 10), "Aporte 1", None, NOW)
    ev2 = GoalReservationEvent("ev2", goal.id, mid_acc.id, 20_000, date(2026, 7, 5), "Aporte 2", None, NOW)
    snap = FinanceSnapshot(accounts=(mid_acc,), goals=(goal,), goal_reservation_events=(ev1, ev2))

    d1 = date(2026, 5, 31)
    assert str(AccountBalanceEngine.compute_account_balance(mid_acc, snap, d1)) == exp["2026-05-31"]["balanceCents"]
    assert str(AccountBalanceEngine.compute_reserved_for_account(mid_acc.id, snap, d1)) == exp["2026-05-31"]["reservedCents"]
    assert str(PlanningEngine.compute_goal_summaries(snap, d1)[0].total_reserved_cents) == exp["2026-05-31"]["goalReservedCents"]

    d2 = date(2026, 6, 15)
    c2 = AccountBalanceEngine.compute_consolidated(snap, d2)
    assert str(c2.total_balance_cents) == exp["2026-06-15"]["balanceCents"]
    assert str(c2.total_reserved_cents) == exp["2026-06-15"]["reservedCents"]
    assert str(c2.total_free_balance_cents) == exp["2026-06-15"]["freeBalanceCents"]
    assert str(PlanningEngine.compute_goal_summaries(snap, d2)[0].total_reserved_cents) == exp["2026-06-15"]["goalReservedCents"]

    d3 = date(2026, 7, 10)
    assert str(AccountBalanceEngine.compute_reserved_for_account(mid_acc.id, snap, d3)) == exp["2026-07-10"]["reservedCents"]
    assert str(PlanningEngine.compute_goal_summaries(snap, d3)[0].total_reserved_cents) == exp["2026-07-10"]["goalReservedCents"]


def test_long_term_recurrences_past_5_years_without_truncation() -> None:
    exp = FIXTURES["long_term_recurrence_past_5_years"]["expected"]
    daily = RecurringRule("r_daily", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Café", 1_000, CAT_EXP.id, None, ACC.id, None, RecurringFrequency.CUSTOM_DAYS, 1, date(2020, 1, 1), None, True, None, NOW, NOW)
    jan_daily = PlanningEngine.generate_planned_dates_in_range(daily, date(2026, 1, 1), date(2026, 1, 31))
    assert len(jan_daily) == exp["dailyJan2026Count"]

    weekly = RecurringRule("r_weekly", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Café", 1_000, CAT_EXP.id, None, ACC.id, None, RecurringFrequency.WEEKLY, 1, date(2018, 1, 1), None, True, None, NOW, NOW)
    jan_weekly = PlanningEngine.generate_planned_dates_in_range(weekly, date(2026, 1, 1), date(2026, 1, 31))
    assert [d.isoformat() for d in jan_weekly] == exp["weeklyJan2026Dates"]

    monthly = RecurringRule("r_monthly", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Aluguel", 1_000, CAT_EXP.id, None, ACC.id, None, RecurringFrequency.MONTHLY, 1, date(2020, 1, 31), None, True, None, NOW, NOW)
    spring_2028 = PlanningEngine.generate_planned_dates_in_range(monthly, date(2028, 1, 1), date(2028, 4, 30))
    assert [d.isoformat() for d in spring_2028] == exp["monthlySpring2028Dates"]


def test_projection_future_entries_transfers_realized_recurrence_and_partial_debt() -> None:
    exp = FIXTURES["projection_future_entries_transfers_and_no_duplication"]["expected"]
    today = date(2026, 12, 5)
    acc2 = Account("acc2", "Poupança", AccountType.BANK, 20_000, date(2026, 1, 1), 0xFF2563EB, "savings", False, NOW, NOW)
    cat_inc = Category("cat_inc", CategoryType.INCOME, "Salário", 0xFF15803D, "payments", False, NOW, NOW)

    fut_inc = Transaction("t_inc", TransactionType.RECEIPT, CashFlowDirection.IN, "Bônus", 40_000, cat_inc.id, None, date(2026, 12, 12), None, None, ACC.id, None, None, NOW, NOW)
    fut_exp = Transaction("t_exp", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Internet já confirmada", 10_000, CAT_EXP.id, None, date(2026, 12, 14), None, None, ACC.id, "RECURRING", "occ_realized", NOW, NOW)
    tr_out = Transaction("t_trout", TransactionType.TRANSFER_OUT, CashFlowDirection.OUT, "Transf", 30_000, None, None, date(2026, 12, 15), None, None, ACC.id, "TRANSFER", "tr_fut", NOW, NOW)
    tr_in = Transaction("t_trin", TransactionType.TRANSFER_IN, CashFlowDirection.IN, "Transf", 30_000, None, None, date(2026, 12, 15), None, None, acc2.id, "TRANSFER", "tr_fut", NOW, NOW)
    fut_tr = Transfer("tr_fut", ACC.id, acc2.id, 30_000, date(2026, 12, 15), None, None, tr_out.id, tr_in.id, NOW, NOW)

    rule = RecurringRule("rr_net", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Internet", 10_000, CAT_EXP.id, None, ACC.id, None, RecurringFrequency.MONTHLY, 1, date(2026, 12, 14), None, True, None, NOW, NOW)
    occ_real = RecurringOccurrence("occ_realized", rule.id, date(2026, 12, 14), date(2026, 12, 14), 10_000, OccurrenceStatus.REALIZED, "TRANSACTION", fut_exp.id, None, None, NOW, NOW)

    loan = Loan("l_part", "Banco", "Empréstimo", 50_000, 50_000, 0, date(2026, 11, 1), None, None, ACC.id, 1, 0, True, None, None, NOW, NOW)
    li = LoanInstallment("li_part", loan.id, 1, date(2026, 12, 18), 50_000, 0, NOW, NOW)
    lp_tx = Transaction("t_lpay", TransactionType.LOAN_PAYMENT, CashFlowDirection.OUT, "Pgto parcial", 20_000, None, None, date(2026, 12, 2), None, None, ACC.id, "LOAN_PAYMENT", "lp1", NOW, NOW)
    lp = LoanPayment("lp1", li.id, ACC.id, 20_000, date(2026, 12, 2), None, lp_tx.id, None, NOW, NOW)

    snap = FinanceSnapshot(
        accounts=(ACC, acc2), categories=(CAT_EXP, cat_inc),
        transactions=(fut_inc, fut_exp, tr_out, tr_in, lp_tx), transfers=(fut_tr,),
        loans=(loan,), loan_installments=(li,), loan_payments=(lp,),
        recurring_rules=(rule,), recurring_occurrences=(occ_real,),
    )

    cons = PlanningEngine.compute_cashflow_projection(snap, today, 1)
    assert str(cons.starting_real_balance_cents) == exp["consolidated"]["startingBalanceCents"]
    assert str(cons.months[0].expected_inflows_cents) == exp["consolidated"]["inflowsCents"]
    assert str(cons.months[0].expected_outflows_cents) == exp["consolidated"]["outflowsCents"]
    assert str(cons.months[0].closing_balance_cents) == exp["consolidated"]["closingBalanceCents"]

    a1 = PlanningEngine.compute_cashflow_projection(snap, today, 1, account_id=ACC.id)
    assert str(a1.starting_real_balance_cents) == exp["acc1"]["startingBalanceCents"]
    assert str(a1.months[0].expected_outflows_cents) == exp["acc1"]["outflowsCents"]
    assert str(a1.months[0].closing_balance_cents) == exp["acc1"]["closingBalanceCents"]

    a2 = PlanningEngine.compute_cashflow_projection(snap, today, 1, account_id=acc2.id)
    assert str(a2.starting_real_balance_cents) == exp["acc2"]["startingBalanceCents"]
    assert str(a2.months[0].expected_inflows_cents) == exp["acc2"]["inflowsCents"]
    assert str(a2.months[0].closing_balance_cents) == exp["acc2"]["closingBalanceCents"]


def test_budget_scenario_overlap_and_intra_month_negative_dip() -> None:
    exp = FIXTURES["projection_budget_scenario_and_intra_month_negative_dip"]["expected"]
    today = date(2026, 12, 5)
    thin = Account("acc1", "Conta Principal", AccountType.BANK, 50_000, date(2026, 1, 1), 0xFF0D6E5B, "account_balance", False, NOW, NOW)
    cat_inc = Category("cat_inc", CategoryType.INCOME, "Receita", 0xFF15803D, "payments", False, NOW, NOW)
    rule = RecurringRule("rr_dip", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Despesa Rec", 40_000, CAT_EXP.id, None, thin.id, None, RecurringFrequency.MONTHLY, 1, date(2026, 12, 10), None, True, None, NOW, NOW)
    fut_dir = Transaction("tx_dip", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Compra avulsa", 40_000, None, None, date(2026, 12, 10), None, None, thin.id, None, None, NOW, NOW)
    fut_inc = Transaction("tx_rec_dip", TransactionType.RECEIPT, CashFlowDirection.IN, "Entrada", 100_000, cat_inc.id, None, date(2026, 12, 20), None, None, thin.id, None, None, NOW, NOW)
    budget = Budget("b_overlap", CAT_EXP.id, YearMonth(2026, 12), 100_000, 80, 100, False, NOW, NOW)

    snap = FinanceSnapshot(
        accounts=(thin,), categories=(CAT_EXP, cat_inc), transactions=(fut_dir, fut_inc),
        recurring_rules=(rule,), budgets=(budget,),
    )
    no_b = PlanningEngine.compute_cashflow_projection(snap, today, 1, include_budget_scenario=False)
    m0 = no_b.months[0]
    assert str(m0.closing_balance_cents) == exp["withoutBudget"]["closingBalanceCents"]
    assert str(m0.lowest_projected_balance_cents) == exp["withoutBudget"]["lowestProjectedBalanceCents"]
    assert m0.lowest_balance_date == date.fromisoformat(exp["withoutBudget"]["lowestBalanceDate"])
    assert m0.has_intra_month_negative_balance is exp["withoutBudget"]["hasIntraMonthNegativeBalance"]
    assert m0.has_negative_balance_risk is exp["withoutBudget"]["hasNegativeBalanceRisk"]

    with_b = PlanningEngine.compute_cashflow_projection(snap, today, 1, include_budget_scenario=True)
    assert str(with_b.months[0].budget_scenario_extra_outflow_cents) == exp["withBudget"]["budgetScenarioExtraOutflowCents"]
    assert str(with_b.months[0].closing_balance_cents) == exp["withBudget"]["closingBalanceCents"]

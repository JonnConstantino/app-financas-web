from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from app.domain.dates import DateRange, YearMonth
from app.domain.enums import (
    AccountType,
    CashFlowDirection,
    CategoryType,
    FinancialMode,
    InvoiceStatus,
    TransactionType,
)
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.financial_report_engine import FinancialReportEngine, ReportFilter
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import (
    Account,
    Category,
    CreditAdjustment,
    CreditCard,
    CreditInstallment,
    CreditPurchase,
    FinanceSnapshot,
    Invoice,
    InvoicePayment,
    Loan,
    LoanAdjustment,
    LoanInstallment,
    LoanPayment,
    Transaction,
    Transfer,
)
from tests.conftest import REPO_ROOT

NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 15)
DEC_RANGE = DateRange(date(2026, 12, 1), date(2026, 12, 31))

ACC_NUBANK = Account("acc1", "Nubank", AccountType.BANK, 100_000, date(2026, 12, 1), 0xFF7C3AED, "account_balance", False, NOW, NOW)
ACC_BB = Account("acc2", "Banco do Brasil", AccountType.BANK, 0, date(2026, 12, 1), 0xFFEAB308, "account_balance", False, NOW, NOW)
CAT_SALARY = Category("cat_inc", CategoryType.INCOME, "Salário", 0xFF15803D, "payments", False, NOW, NOW)
CAT_MARKET = Category("cat_exp", CategoryType.EXPENSE, "Mercado", 0xFF16A34A, "shopping_cart", False, NOW, NOW)
CARD_NU = CreditCard("card1", "acc1", "Roxinho", 500_000, 5, 15, 0xFF7C3AED, False, NOW, NOW)

FIXTURES = {
    s["id"]: s
    for s in json.loads((REPO_ROOT / "contracts" / "fixtures" / "financial_parity_v1.json").read_text(encoding="utf-8"))[
        "financialScenarios"
    ]
}


def test_section_12_official_financial_integrity_example_exact_cent() -> None:
    fx = FIXTURES["section_12_official_example"]
    tx_receipt = Transaction("tx1", TransactionType.RECEIPT, CashFlowDirection.IN, "Freela", 50_000, CAT_SALARY.id, None, date(2026, 12, 2), None, None, ACC_NUBANK.id, None, None, NOW, NOW)
    tx_direct = Transaction("tx2", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Mercado", 10_000, CAT_MARKET.id, None, date(2026, 12, 3), None, None, ACC_NUBANK.id, None, None, NOW, NOW)
    tx_tr_out = Transaction("tx3", TransactionType.TRANSFER_OUT, CashFlowDirection.OUT, "Transferência", 20_000, None, None, date(2026, 12, 4), None, None, ACC_NUBANK.id, "TRANSFER", "tr1", NOW, NOW)
    tx_tr_in = Transaction("tx4", TransactionType.TRANSFER_IN, CashFlowDirection.IN, "Transferência", 20_000, None, None, date(2026, 12, 4), None, None, ACC_BB.id, "TRANSFER", "tr1", NOW, NOW)
    transfer = Transfer("tr1", ACC_NUBANK.id, ACC_BB.id, 20_000, date(2026, 12, 4), None, None, tx_tr_out.id, tx_tr_in.id, NOW, NOW)

    purchase = CreditPurchase("cp1", CARD_NU.id, CAT_MARKET.id, "Compras", None, 30_000, date(2026, 12, 2), None, 3, YearMonth(2026, 12), 0, None, NOW, NOW)
    inv1 = Invoice("inv1", CARD_NU.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    inv2 = Invoice("inv2", CARD_NU.id, YearMonth(2027, 1), date(2027, 1, 5), date(2027, 1, 15), NOW, NOW)
    inv3 = Invoice("inv3", CARD_NU.id, YearMonth(2027, 2), date(2027, 2, 5), date(2027, 2, 15), NOW, NOW)
    inst1 = CreditInstallment("ci1", purchase.id, inv1.id, 1, 10_000, 0, NOW, NOW)
    inst2 = CreditInstallment("ci2", purchase.id, inv2.id, 2, 10_000, 0, NOW, NOW)
    inst3 = CreditInstallment("ci3", purchase.id, inv3.id, 3, 10_000, 0, NOW, NOW)

    snap_before = FinanceSnapshot(
        accounts=(ACC_NUBANK, ACC_BB),
        credit_cards=(CARD_NU,),
        categories=(CAT_SALARY, CAT_MARKET),
        transactions=(tx_receipt, tx_direct, tx_tr_out, tx_tr_in),
        transfers=(transfer,),
        credit_purchases=(purchase,),
        invoices=(inv1, inv2, inv3),
        credit_installments=(inst1, inst2, inst3),
    )

    exp_before = fx["expectedBeforePayment"]
    bal_before = AccountBalanceEngine.compute_consolidated(snap_before, TODAY)
    assert str(bal_before.total_balance_cents) == exp_before["consolidatedBalanceCents"]
    by_acc = {s.account.id: str(s.current_balance_cents) for s in bal_before.account_summaries}
    assert by_acc == exp_before["accountBalances"]

    budget_before = FinancialReportEngine.compute_period_report(snap_before, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert str(budget_before.income_cents) == exp_before["budgetMode"]["incomeCents"]
    assert str(budget_before.expense_cents) == exp_before["budgetMode"]["expenseCents"]
    assert str(budget_before.realized_expense_cents) == exp_before["budgetMode"]["realizedExpenseCents"]
    assert str(budget_before.pending_expense_cents) == exp_before["budgetMode"]["pendingExpenseCents"]
    assert str(budget_before.result_cents) == exp_before["budgetMode"]["resultCents"]
    assert str(budget_before.total_credit_card_debt_cents) == exp_before["budgetMode"]["totalCreditCardDebtCents"]

    pay_tx = Transaction("tx_pay1", TransactionType.INVOICE_PAYMENT, CashFlowDirection.OUT, "Pgto fatura", 10_000, None, None, date(2026, 12, 14), None, None, ACC_NUBANK.id, "INVOICE_PAYMENT", "ip1", NOW, NOW)
    inv_pay = InvoicePayment("ip1", inv1.id, ACC_NUBANK.id, 10_000, date(2026, 12, 14), None, pay_tx.id, None, NOW, NOW)
    allocs = CreditCardEngine.compute_deterministic_allocations(
        invoice_id=inv1.id,
        payments=[inv_pay],
        installments=[inst1],
        purchases_by_id={purchase.id: purchase},
        adjustments=[],
        now=NOW,
    )
    snap_after = FinanceSnapshot(
        accounts=snap_before.accounts,
        credit_cards=snap_before.credit_cards,
        categories=snap_before.categories,
        transactions=snap_before.transactions + (pay_tx,),
        transfers=snap_before.transfers,
        credit_purchases=snap_before.credit_purchases,
        invoices=snap_before.invoices,
        credit_installments=snap_before.credit_installments,
        invoice_payments=(inv_pay,),
        invoice_allocations=tuple(allocs),
    )

    exp_after = fx["expectedAfterFirstInvoicePayment"]
    assert str(AccountBalanceEngine.compute_consolidated(snap_after, TODAY).total_balance_cents) == exp_after["consolidatedBalanceCents"]
    budget_after = FinancialReportEngine.compute_period_report(snap_after, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert str(budget_after.expense_cents) == exp_after["budgetMode"]["expenseCents"]
    assert str(budget_after.realized_expense_cents) == exp_after["budgetMode"]["realizedExpenseCents"]
    assert str(budget_after.pending_expense_cents) == exp_after["budgetMode"]["pendingExpenseCents"]
    assert str(budget_after.total_credit_card_debt_cents) == exp_after["budgetMode"]["totalCreditCardDebtCents"]

    purchases_mode = FinancialReportEngine.compute_period_report(snap_after, ReportFilter(DEC_RANGE, FinancialMode.PURCHASES), TODAY)
    assert str(purchases_mode.expense_cents) == exp_after["purchasesMode"]["expenseCents"]

    cash_mode = FinancialReportEngine.compute_period_report(snap_after, ReportFilter(DEC_RANGE, FinancialMode.CASH), TODAY)
    assert str(cash_mode.expense_cents) == exp_after["cashMode"]["expenseCents"]


def test_closing_day_31_and_preexisting_16x_and_overdue_status() -> None:
    feb = CreditCardEngine.compute_cycle_window(YearMonth(2026, 2), 31, 10)
    assert feb.closing_date == date(2026, 2, 28)
    assert feb.due_date == date(2026, 3, 10)
    mar = CreditCardEngine.compute_cycle_window(YearMonth(2026, 3), 31, 10)
    assert mar.closing_date == date(2026, 3, 31)
    assert mar.due_date == date(2026, 4, 10)
    assert CreditCardEngine.determine_default_first_cycle(date(2026, 3, 31), 31, 10).cycle == YearMonth(2026, 4)

    preview = CreditCardEngine.preview_installments(160_000, 16, YearMonth(2026, 7), 5, 15, historical_paid_count=5)
    assert len(preview) == 16
    assert sum(1 for p in preview if p.is_historical_paid) == 5
    assert sum(1 for p in preview if not p.is_historical_paid) == 11
    assert sum(p.amount_cents for p in preview) == 160_000

    status = CreditCardEngine.derive_invoice_status(
        net_total_cents=50_000,
        total_paid_cents=20_000,
        remaining_cents=30_000,
        closing_date=date(2026, 11, 5),
        due_date=date(2026, 11, 15),
        as_of_date=date(2026, 11, 16),
    )
    assert status == InvoiceStatus.OVERDUE


def test_new_loan_and_early_settlement_with_discount() -> None:
    exp = FIXTURES["loan_new_and_early_settlement_discount"]["expected"]
    disb = Transaction("tx_loan_in", TransactionType.LOAN_DISBURSEMENT, CashFlowDirection.IN, "Empréstimo", 100_000, None, None, date(2026, 12, 2), None, None, ACC_NUBANK.id, "LOAN_DISBURSEMENT", "loan1", NOW, NOW)
    loan = Loan("loan1", "Banco X", "Pessoal", 100_000, 120_000, 20_000, date(2026, 12, 2), None, ACC_NUBANK.id, ACC_NUBANK.id, 3, 0, False, None, disb.id, NOW, NOW)
    li1 = LoanInstallment("li1", loan.id, 1, date(2027, 1, 10), 40_000, 0, NOW, NOW)
    li2 = LoanInstallment("li2", loan.id, 2, date(2027, 2, 10), 40_000, 0, NOW, NOW)
    li3 = LoanInstallment("li3", loan.id, 3, date(2027, 3, 10), 40_000, 0, NOW, NOW)

    snap = FinanceSnapshot(accounts=(ACC_NUBANK,), transactions=(disb,), loans=(loan,), loan_installments=(li1, li2, li3))
    assert str(AccountBalanceEngine.compute_account_balance(ACC_NUBANK, snap, TODAY)) == exp["balanceAfterDisbursementCents"]
    rep = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert str(rep.income_cents) == exp["incomeAfterDisbursementCents"]
    assert str(rep.total_loan_debt_cents) == exp["loanDebtBeforeSettlementCents"]

    summary = LoanEngine.build_loan_summaries(snap, TODAY)[0]
    plan = LoanEngine.plan_early_full_settlement(summary, actual_pay_cents=105_000)
    assert str(plan.total_discount_cents) == exp["totalDiscountCents"]

    pay_txs = []
    loan_pays = []
    for idx, (inst_id, amt) in enumerate(plan.per_installment_payment.items()):
        tx_id = f"lpay_tx_{idx}"
        pay_txs.append(Transaction(tx_id, TransactionType.LOAN_PAYMENT, CashFlowDirection.OUT, "Quitação", amt, None, None, TODAY, None, None, ACC_NUBANK.id, "LOAN_PAYMENT", f"lp_{idx}", NOW, NOW))
        loan_pays.append(LoanPayment(f"lp_{idx}", inst_id, ACC_NUBANK.id, amt, TODAY, None, tx_id, "Acordo", NOW, NOW))
    adjs = [
        LoanAdjustment(f"la_{idx}", loan.id, inst_id, disc, TODAY, "Desconto quitação", NOW, NOW)
        for idx, (inst_id, disc) in enumerate(plan.per_installment_discount.items())
    ]

    settled = FinanceSnapshot(
        accounts=snap.accounts,
        transactions=snap.transactions + tuple(pay_txs),
        loans=snap.loans,
        loan_installments=snap.loan_installments,
        loan_payments=tuple(loan_pays),
        loan_adjustments=tuple(adjs),
    )
    assert str(AccountBalanceEngine.compute_account_balance(ACC_NUBANK, settled, TODAY)) == exp["balanceAfterSettlementCents"]
    settled_sum = LoanEngine.build_loan_summaries(settled, TODAY)[0]
    assert str(settled_sum.remaining_cents) == exp["loanDebtAfterSettlementCents"]
    assert settled_sum.is_paid_off
    rep_after = FinancialReportEngine.compute_period_report(settled, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert str(rep_after.income_cents) == exp["incomeAfterSettlementCents"]


def test_balance_adjustment_excluded_from_income_and_expense() -> None:
    adj = Transaction("adj1", TransactionType.BALANCE_ADJUSTMENT, CashFlowDirection.IN, "Conciliação", 25_000, None, None, TODAY, None, "Ajuste", ACC_NUBANK.id, "RECONCILIATION", None, NOW, NOW)
    snap = FinanceSnapshot(accounts=(ACC_NUBANK,), transactions=(adj,))
    assert AccountBalanceEngine.compute_account_balance(ACC_NUBANK, snap, TODAY) == 125_000
    rep = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert rep.income_cents == 0
    assert rep.expense_cents == 0


def test_refund_prior_period_negative_net_purchases_and_calendar() -> None:
    exp = FIXTURES["refund_prior_period_negative_net_purchases"]["expected"]
    nov_p = CreditPurchase("cp_nov", CARD_NU.id, CAT_MARKET.id, "Notebook", None, 20_000, date(2026, 11, 20), None, 1, YearMonth(2026, 12), 0, None, NOW, NOW)
    inv_dec = Invoice("inv_dec", CARD_NU.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    inst_dec = CreditInstallment("ci_dec", nov_p.id, inv_dec.id, 1, 20_000, 0, NOW, NOW)
    dec_ref = CreditAdjustment("adj_dec", nov_p.id, inv_dec.id, 20_000, date(2026, 12, 6), "Estorno total", NOW, NOW)
    tx_inc = Transaction("tx_inc", TransactionType.RECEIPT, CashFlowDirection.IN, "Salário", 100_000, CAT_SALARY.id, None, date(2026, 12, 5), None, None, ACC_NUBANK.id, None, None, NOW, NOW)

    snap = FinanceSnapshot(
        accounts=(ACC_NUBANK,),
        credit_cards=(CARD_NU,),
        categories=(CAT_SALARY, CAT_MARKET),
        transactions=(tx_inc,),
        credit_purchases=(nov_p,),
        invoices=(inv_dec,),
        credit_installments=(inst_dec,),
        credit_adjustments=(dec_ref,),
    )

    rep = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.PURCHASES), TODAY)
    assert str(rep.gross_expense_cents) == exp["grossExpenseCents"]
    assert str(rep.refunds_cents) == exp["refundsCents"]
    assert str(rep.expense_cents) == exp["expenseCents"]
    assert str(rep.realized_expense_cents) == exp["realizedExpenseCents"]
    assert str(rep.result_cents) == exp["resultCents"]
    assert str(sum(i.total_cents for i in rep.expense_breakdown)) == exp["breakdownSumCents"]
    assert rep.expense_breakdown[0].percentage == pytest.approx(0.0, abs=1e-4)

    cal = FinancialReportEngine.build_calendar_month(snap, YearMonth(2026, 12), TODAY, mode=FinancialMode.PURCHASES)
    assert str(cal.total_realized_expense_cents) == exp["expenseCents"]
    assert str(cal.days[date(2026, 12, 6)].realized_expense_cents) == exp["calendarDay20261206RealizedExpenseCents"]
    assert cal.days[date(2026, 12, 6)].intensity_level == exp["calendarDay20261206IntensityLevel"]


def test_refund_exceeding_one_category_and_period_only_refunds() -> None:
    exp = FIXTURES["refund_exceeding_one_category_keeps_breakdown_sum"]["expected"]
    cat_health = Category("cat_health", CategoryType.EXPENSE, "Saúde", 0xFFDC2626, "medical_services", False, NOW, NOW)
    tx_h = Transaction("tx_h", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Farmácia", 10_000, cat_health.id, None, date(2026, 12, 2), None, None, ACC_NUBANK.id, None, None, NOW, NOW)
    tx_m = Transaction("tx_m", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Supermercado", 30_000, CAT_MARKET.id, None, date(2026, 12, 3), None, None, ACC_NUBANK.id, None, None, NOW, NOW)
    p_h = CreditPurchase("cp_h", CARD_NU.id, cat_health.id, "Exame Nov", None, 15_000, date(2026, 11, 10), None, 1, YearMonth(2026, 12), 0, None, NOW, NOW)
    inv = Invoice("inv_dec", CARD_NU.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    ci_h = CreditInstallment("ci_h", p_h.id, inv.id, 1, 15_000, 0, NOW, NOW)
    ref_h = CreditAdjustment("adj_h", p_h.id, inv.id, 15_000, date(2026, 12, 8), "Reembolso", NOW, NOW)

    snap = FinanceSnapshot(
        accounts=(ACC_NUBANK,),
        credit_cards=(CARD_NU,),
        categories=(CAT_MARKET, cat_health),
        transactions=(tx_h, tx_m),
        credit_purchases=(p_h,),
        invoices=(inv,),
        credit_installments=(ci_h,),
        credit_adjustments=(ref_h,),
    )
    rep = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.PURCHASES), TODAY)
    assert str(rep.gross_expense_cents) == exp["grossExpenseCents"]
    assert str(rep.refunds_cents) == exp["refundsCents"]
    assert str(rep.expense_cents) == exp["expenseCents"]
    assert str(rep.result_cents) == exp["resultCents"]
    assert sum(i.total_cents for i in rep.expense_breakdown) == rep.expense_cents
    m_item = next(i for i in rep.expense_breakdown if i.category_id == CAT_MARKET.id)
    h_item = next(i for i in rep.expense_breakdown if i.category_id == cat_health.id)
    assert str(m_item.total_cents) == exp["marketNetCents"]
    assert m_item.percentage == pytest.approx(exp["marketPercentage"], abs=1e-3)
    assert str(h_item.total_cents) == exp["healthNetCents"]
    assert str(h_item.gross_cents) == exp["healthGrossCents"]
    assert str(h_item.refund_cents) == exp["healthRefundCents"]
    assert h_item.percentage == pytest.approx(exp["healthPercentage"], abs=1e-3)

    # Period with only refunds
    snap_only = FinanceSnapshot(
        accounts=(ACC_NUBANK,),
        credit_cards=(CARD_NU,),
        categories=(cat_health,),
        credit_purchases=(p_h,),
        invoices=(inv,),
        credit_installments=(ci_h,),
        credit_adjustments=(ref_h,),
    )
    rep_only = FinancialReportEngine.compute_period_report(snap_only, ReportFilter(DEC_RANGE, FinancialMode.PURCHASES), TODAY)
    assert rep_only.expense_cents == -15_000
    assert rep_only.result_cents == 15_000


def test_partial_invoice_payment_plus_refund_consistency() -> None:
    exp = FIXTURES["partial_invoice_payment_plus_refund_consistency"]["expected"]
    cat_tech = Category("cat_tech", CategoryType.EXPENSE, "Eletrônicos", 0xFF2563EB, "devices", False, NOW, NOW)
    pa = CreditPurchase("cp_a", CARD_NU.id, CAT_MARKET.id, "Compra A", None, 10_000, date(2026, 12, 1), None, 1, YearMonth(2026, 12), 0, None, NOW, NOW)
    pb = CreditPurchase("cp_b", CARD_NU.id, cat_tech.id, "Compra B", None, 10_000, date(2026, 12, 2), None, 1, YearMonth(2026, 12), 0, None, NOW, NOW)
    inv = Invoice("inv_dec", CARD_NU.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    cia = CreditInstallment("ci_a", pa.id, inv.id, 1, 10_000, 0, NOW, NOW)
    cib = CreditInstallment("ci_b", pb.id, inv.id, 1, 10_000, 0, NOW, NOW)

    pay_tx = Transaction("tx_p", TransactionType.INVOICE_PAYMENT, CashFlowDirection.OUT, "Pgto parcial", 12_000, None, None, date(2026, 12, 10), None, None, ACC_NUBANK.id, "INVOICE_PAYMENT", "ip1", NOW, NOW)
    payment = InvoicePayment("ip1", inv.id, ACC_NUBANK.id, 12_000, date(2026, 12, 10), None, pay_tx.id, None, NOW, NOW)
    refund = CreditAdjustment("adj_b", pb.id, inv.id, 5_000, date(2026, 12, 12), "Estorno parcial B", NOW, NOW)

    allocs = CreditCardEngine.compute_deterministic_allocations(
        invoice_id=inv.id,
        payments=[payment],
        installments=[cia, cib],
        purchases_by_id={pa.id: pa, pb.id: pb},
        adjustments=[refund],
        now=NOW,
    )
    snap = FinanceSnapshot(
        accounts=(ACC_NUBANK,),
        credit_cards=(CARD_NU,),
        categories=(CAT_MARKET, cat_tech),
        transactions=(pay_tx,),
        credit_purchases=(pa, pb),
        invoices=(inv,),
        credit_installments=(cia, cib),
        invoice_payments=(payment,),
        invoice_allocations=tuple(allocs),
        credit_adjustments=(refund,),
    )

    inv_sum = CreditCardEngine.build_invoice_summaries(snap, TODAY)[0]
    assert str(inv_sum.gross_cents) == exp["invoiceGrossCents"]
    assert str(inv_sum.adjustment_cents) == exp["invoiceAdjustmentCents"]
    assert str(inv_sum.net_total_cents) == exp["invoiceNetTotalCents"]
    assert str(inv_sum.total_paid_cents) == exp["invoiceTotalPaidCents"]
    assert str(inv_sum.remaining_cents) == exp["invoiceRemainingCents"]
    assert inv_sum.total_paid_cents + inv_sum.remaining_cents == inv_sum.net_total_cents

    budget = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.BUDGET), TODAY)
    assert str(budget.expense_cents) == exp["budgetExpenseCents"]
    assert str(budget.realized_expense_cents) == exp["budgetRealizedCents"]
    assert str(budget.pending_expense_cents) == exp["budgetPendingCents"]

    cash = FinancialReportEngine.compute_period_report(snap, ReportFilter(DEC_RANGE, FinancialMode.CASH), TODAY)
    assert str(cash.expense_cents) == exp["cashExpenseCents"]
    assert sum(i.total_cents for i in cash.expense_breakdown) == cash.expense_cents

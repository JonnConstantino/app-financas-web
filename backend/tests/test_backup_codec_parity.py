from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.domain.dates import YearMonth
from app.domain.enums import (
    AccountType,
    CashFlowDirection,
    CategoryType,
    GoalState,
    OccurrenceStatus,
    RecurringFrequency,
    RecurringPaymentMethod,
    TransactionType,
)
from app.domain.finance.backup_codec import BackupCodec
from app.domain.finance.models import (
    Account,
    Budget,
    Category,
    CreditAdjustment,
    CreditCard,
    CreditInstallment,
    CreditPurchase,
    FinanceSnapshot,
    Goal,
    GoalReservationEvent,
    Invoice,
    RecurringOccurrence,
    RecurringRule,
    Transaction,
    Transfer,
)
from app.domain.money import MAX_CENTS

NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 8)


def _sample_snapshot() -> FinanceSnapshot:
    acc = Account("acc1", "Nubank", AccountType.BANK, 100_000, date(2026, 1, 1), 0xFF7C3AED, "account_balance", False, NOW, NOW)
    cat = Category("cat1", CategoryType.EXPENSE, "Mercado", 0xFF16A34A, "shopping_cart", False, NOW, NOW)
    tx = Transaction("tx1", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Café", 12_345, cat.id, "Padaria", TODAY, None, None, acc.id, None, None, NOW, NOW)
    goal = Goal("g1", "Viagem", 500_000, date(2027, 6, 1), 0xFF2563EB, "savings", GoalState.ACTIVE, None, NOW, NOW)
    res = GoalReservationEvent("res1", goal.id, acc.id, 20_000, TODAY, "Reserva inicial", None, NOW)
    rule = RecurringRule("rr1", CategoryType.EXPENSE, RecurringPaymentMethod.ACCOUNT, "Internet", 9_990, cat.id, None, acc.id, None, RecurringFrequency.MONTHLY, 1, date(2026, 12, 10), None, True, None, NOW, NOW)
    budget = Budget("b1", cat.id, YearMonth(2026, 12), 50_000, 80, 100, True, NOW, NOW)
    return FinanceSnapshot(
        accounts=(acc,),
        categories=(cat,),
        transactions=(tx,),
        goals=(goal,),
        goal_reservation_events=(res,),
        recurring_rules=(rule,),
        budgets=(budget,),
    )


def test_encrypted_backup_round_trip_and_tamper_resistance() -> None:
    snap = _sample_snapshot()
    raw = BackupCodec.encode(snap, password="SenhaForte123", app_version="1.0.0", exported_at=NOW)
    assert b"Nubank" not in raw

    preview = BackupCodec.decode_and_validate(raw, password="SenhaForte123")
    assert preview.account_count == 1
    assert preview.goal_count == 1
    assert preview.recurring_rule_count == 1
    assert preview.consolidated_balance_cents == 87_655
    assert preview.snapshot.transactions[0].id == "tx1"

    with pytest.raises(ValueError):
        BackupCodec.decode_and_validate(raw, password="SenhaErrada999")

    tampered = bytearray(raw)
    tampered[len(tampered) // 2] ^= 0xFF
    with pytest.raises(ValueError):
        BackupCodec.decode_and_validate(bytes(tampered), password="SenhaForte123")


def test_backup_rejects_future_schema_and_broken_invariants() -> None:
    future = b'{"format":"MY_FINANCE_BACKUP","schemaVersion":99,"appVersion":"9.0.0","exportedAtEpochMillis":1700000000000,"encrypted":false}'
    with pytest.raises(ValueError, match="versão mais recente"):
        BackupCodec.decode_and_validate(future)

    base = _sample_snapshot()
    # 1. Broken FK on invoice
    bad_inv = Invoice("inv_bad", "missing_card", YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(FinanceSnapshot(accounts=base.accounts, invoices=(bad_inv,)), password=None, app_version="1.0.0", exported_at=NOW)

    # 2. Mismatched CreditPurchase installment sum
    card = CreditCard("card1", "acc1", "Nu", 500_000, 5, 15, 0xFF7C3AED, False, NOW, NOW)
    inv = Invoice("inv1", card.id, YearMonth(2026, 12), date(2026, 12, 5), date(2026, 12, 15), NOW, NOW)
    cp = CreditPurchase("cp1", card.id, "cat1", "Compra", None, 30_000, TODAY, None, 2, YearMonth(2026, 12), 0, None, NOW, NOW)
    ci1 = CreditInstallment("ci1", cp.id, inv.id, 1, 10_000, 0, NOW, NOW)
    ci2 = CreditInstallment("ci2", cp.id, inv.id, 2, 10_000, 0, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts, categories=base.categories, credit_cards=(card,), invoices=(inv,), credit_purchases=(cp,), credit_installments=(ci1, ci2)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )

    # 3. Transfer amount mismatch
    acc2 = Account("acc2", "BB", AccountType.BANK, 0, date(2026, 1, 1), 0xFFEAB308, "account_balance", False, NOW, NOW)
    tx_out = Transaction("t_out", TransactionType.TRANSFER_OUT, CashFlowDirection.OUT, "T", 10_000, None, None, TODAY, None, None, "acc1", "TRANSFER", "tr1", NOW, NOW)
    tx_in = Transaction("t_in", TransactionType.TRANSFER_IN, CashFlowDirection.IN, "T", 9_000, None, None, TODAY, None, None, "acc2", "TRANSFER", "tr1", NOW, NOW)
    bad_tr = Transfer("tr1", "acc1", "acc2", 10_000, TODAY, None, None, tx_out.id, tx_in.id, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts + (acc2,), transactions=(tx_out, tx_in), transfers=(bad_tr,)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )

    # 4. Duplicate Budget (categoryId, yearMonth)
    dup_b = Budget("b2", "cat1", YearMonth(2026, 12), 50_000, 80, 100, True, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts, categories=base.categories, budgets=base.budgets + (dup_b,)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )

    # 5. Duplicate RecurringOccurrence (ruleId, plannedDate)
    o1 = RecurringOccurrence("o1", "rr1", TODAY, TODAY, 9_990, OccurrenceStatus.PLANNED, None, None, None, None, NOW, NOW)
    o2 = RecurringOccurrence("o2", "rr1", TODAY, TODAY, 9_990, OccurrenceStatus.PLANNED, None, None, None, None, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts, categories=base.categories, recurring_rules=base.recurring_rules, recurring_occurrences=(o1, o2)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )

    # 6. Out of bounds money & negative credit adjustment
    bad_adj = CreditAdjustment("ca1", cp.id, inv.id, -500, TODAY, "Neg", NOW, NOW)
    ok_ci1 = CreditInstallment("ci1", cp.id, inv.id, 1, 15_000, 0, NOW, NOW)
    ok_ci2 = CreditInstallment("ci2", cp.id, inv.id, 2, 15_000, 0, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts, categories=base.categories, credit_cards=(card,), invoices=(inv,), credit_purchases=(cp,), credit_installments=(ok_ci1, ok_ci2), credit_adjustments=(bad_adj,)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )
    overflow_tx = Transaction("tx_ov", TransactionType.DIRECT_EXPENSE, CashFlowDirection.OUT, "Big", MAX_CENTS + 1, "cat1", None, TODAY, None, None, "acc1", None, None, NOW, NOW)
    with pytest.raises(ValueError):
        BackupCodec.encode(
            FinanceSnapshot(accounts=base.accounts, categories=base.categories, transactions=(overflow_tx,)),
            password=None, app_version="1.0.0", exported_at=NOW,
        )

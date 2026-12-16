from __future__ import annotations

import base64
import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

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
from app.domain.finance.account_balance_engine import AccountBalanceEngine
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
from app.domain.money import is_within_monetary_bounds

CURRENT_BACKUP_SCHEMA_VERSION = 1
MAX_BACKUP_FILE_BYTES = 25 * 1024 * 1024
BACKUP_FORMAT = "MY_FINANCE_BACKUP"
KDF_ALGORITHM = "PBKDF2WithHmacSHA256"
DEFAULT_KDF_ITERATIONS = 120_000
CIPHER_ALGORITHM = "AES/GCM/NoPadding"


@dataclass(frozen=True)
class BackupPreview:
    schema_version: int
    app_version: str
    exported_at: datetime
    encrypted: bool
    total_size_bytes: int
    account_count: int
    category_count: int
    transaction_count: int
    credit_card_count: int
    credit_purchase_count: int
    loan_count: int
    recurring_rule_count: int
    budget_count: int
    goal_count: int
    consolidated_balance_cents: int
    snapshot: FinanceSnapshot


def _to_epoch_millis(dt: datetime) -> int:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(round(dt.timestamp() * 1000))


def _from_epoch_millis(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _derive_aes_key(password: str, salt: bytes, iterations: int) -> bytes:
    if not (10_000 <= iterations <= 1_000_000):
        raise ValueError("Parâmetro KDF inválido.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(password.encode("utf-8"))


def validate_snapshot_integrity(snapshot: FinanceSnapshot) -> None:
    """Exact port of Android BackupCodecImpl.validateSnapshotIntegrity."""

    def check_unique(ids: list[str], label: str) -> None:
        if len(ids) != len(set(ids)):
            raise ValueError(f"IDs duplicados detectados em {label}.")

    check_unique([x.id for x in snapshot.accounts], "Contas")
    check_unique([x.id for x in snapshot.credit_cards], "Cartões")
    check_unique([x.id for x in snapshot.categories], "Categorias")
    check_unique([x.id for x in snapshot.transactions], "Movimentações")
    check_unique([x.id for x in snapshot.transfers], "Transferências")
    check_unique([x.id for x in snapshot.credit_purchases], "Compras")
    check_unique([x.id for x in snapshot.invoices], "Faturas")
    check_unique([x.id for x in snapshot.credit_installments], "Parcelas de cartão")
    check_unique([x.id for x in snapshot.invoice_payments], "Pagamentos de fatura")
    check_unique([x.id for x in snapshot.invoice_allocations], "Alocações de fatura")
    check_unique([x.id for x in snapshot.credit_adjustments], "Estornos/ajustes de cartão")
    check_unique([x.id for x in snapshot.credit_installment_anticipations], "Antecipações de cartão")
    check_unique([x.id for x in snapshot.credit_installment_anticipation_items], "Itens de antecipação de cartão")
    check_unique([x.id for x in snapshot.loans], "Empréstimos")
    check_unique([x.id for x in snapshot.loan_installments], "Parcelas de empréstimo")
    check_unique([x.id for x in snapshot.loan_payments], "Pagamentos de empréstimo")
    check_unique([x.id for x in snapshot.loan_adjustments], "Ajustes de empréstimo")
    check_unique([x.id for x in snapshot.loan_installment_anticipations], "Antecipações de empréstimo")
    check_unique([x.id for x in snapshot.loan_installment_anticipation_items], "Itens de antecipação de empréstimo")
    check_unique([x.id for x in snapshot.recurring_rules], "Recorrências")
    check_unique([x.id for x in snapshot.recurring_occurrences], "Ocorrências")
    check_unique([x.id for x in snapshot.budgets], "Orçamentos")
    check_unique([x.id for x in snapshot.goals], "Metas")
    check_unique([x.id for x in snapshot.goal_reservation_events], "Reservas")
    check_unique([x.type.value for x in snapshot.reminder_preferences], "Preferências de lembrete")

    account_ids = {x.id for x in snapshot.accounts}
    card_ids = {x.id for x in snapshot.credit_cards}
    category_ids = {x.id for x in snapshot.categories}
    tx_by_id = {x.id: x for x in snapshot.transactions}
    tx_ids = set(tx_by_id.keys())
    transfer_ids = {x.id for x in snapshot.transfers}
    purchases_by_id = {x.id: x for x in snapshot.credit_purchases}
    purchase_ids = set(purchases_by_id.keys())
    invoice_ids = {x.id for x in snapshot.invoices}
    cc_inst_ids = {x.id for x in snapshot.credit_installments}
    inv_pay_ids = {x.id for x in snapshot.invoice_payments}
    loan_ids = {x.id for x in snapshot.loans}
    loan_inst_ids = {x.id for x in snapshot.loan_installments}
    rule_ids = {x.id for x in snapshot.recurring_rules}
    goal_ids = {x.id for x in snapshot.goals}

    def check_bounds(cents: int, label: str) -> None:
        if not is_within_monetary_bounds(cents):
            raise ValueError(f"{label} fora dos limites monetários suportados.")

    for acc in snapshot.accounts:
        if not acc.name.strip():
            raise ValueError(f"Conta '{acc.id}' sem nome.")
        check_bounds(acc.opening_balance_cents, f"Saldo inicial de '{acc.name}'")

    for card in snapshot.credit_cards:
        if card.account_id not in account_ids:
            raise ValueError(f"Cartão '{card.name}' referencia conta inexistente.")
        if not (1 <= card.closing_day <= 31 and 1 <= card.due_day <= 31):
            raise ValueError(f"Datas inválidas no cartão '{card.name}'.")
        if card.limit_cents is not None:
            if card.limit_cents <= 0:
                raise ValueError(f"Limite do cartão '{card.name}' deve ser positivo.")
            check_bounds(card.limit_cents, f"Limite do cartão '{card.name}'")

    for tx in snapshot.transactions:
        if tx.account_id not in account_ids:
            raise ValueError(f"Movimentação '{tx.id}' referencia conta inexistente.")
        if tx.amount_cents <= 0:
            raise ValueError(f"Movimentação '{tx.id}' possui valor não positivo.")
        check_bounds(tx.amount_cents, f"Movimentação '{tx.id}'")
        if tx.category_id is not None and tx.category_id not in category_ids:
            raise ValueError(f"Movimentação '{tx.id}' referencia categoria inexistente.")

    for tr in snapshot.transfers:
        if tr.from_account_id not in account_ids or tr.to_account_id not in account_ids:
            raise ValueError(f"Transferência '{tr.id}' referencia conta inexistente.")
        if tr.from_account_id == tr.to_account_id:
            raise ValueError(f"Transferência '{tr.id}' tem origem e destino iguais.")
        if tr.out_transaction_id == tr.in_transaction_id:
            raise ValueError(f"Transferência '{tr.id}' possui mesmo ID de saída e entrada.")
        out_tx = tx_by_id.get(tr.out_transaction_id)
        in_tx = tx_by_id.get(tr.in_transaction_id)
        if out_tx is None:
            raise ValueError(f"Transferência '{tr.id}' sem lançamento de saída.")
        if in_tx is None:
            raise ValueError(f"Transferência '{tr.id}' sem lançamento de entrada.")
        if tr.amount_cents <= 0:
            raise ValueError(f"Transferência '{tr.id}' possui valor inválido.")
        check_bounds(tr.amount_cents, f"Transferência '{tr.id}'")
        if not (
            out_tx.direction == CashFlowDirection.OUT
            and out_tx.amount_cents == tr.amount_cents
            and out_tx.account_id == tr.from_account_id
        ):
            raise ValueError(f"Lançamento de saída inconsistente na transferência '{tr.id}'.")
        if not (
            in_tx.direction == CashFlowDirection.IN
            and in_tx.amount_cents == tr.amount_cents
            and in_tx.account_id == tr.to_account_id
        ):
            raise ValueError(f"Lançamento de entrada inconsistente na transferência '{tr.id}'.")

    inv_keys: set[tuple[str, YearMonth]] = set()
    for inv in snapshot.invoices:
        if inv.card_id not in card_ids:
            raise ValueError(f"Fatura '{inv.id}' referencia cartão inexistente.")
        k = (inv.card_id, inv.cycle)
        if k in inv_keys:
            raise ValueError(f"Fatura duplicada para o mesmo cartão/ciclo ({inv.cycle}).")
        inv_keys.add(k)

    for p in snapshot.credit_purchases:
        if p.card_id not in card_ids or p.category_id not in category_ids:
            raise ValueError(f"Compra '{p.id}' possui referência inválida.")
        if p.total_cents <= 0 or p.installment_count < 1:
            raise ValueError(f"Compra '{p.id}' possui valores inválidos.")
        check_bounds(p.total_cents, f"Compra '{p.id}'")

    cc_inst_keys: set[tuple[str, int]] = set()
    insts_by_purchase: dict[str, list[CreditInstallment]] = defaultdict(list)
    for ci in snapshot.credit_installments:
        if ci.purchase_id not in purchase_ids or ci.invoice_id not in invoice_ids:
            raise ValueError(f"Parcela de cartão '{ci.id}' possui referência inválida.")
        k = (ci.purchase_id, ci.sequence)
        if k in cc_inst_keys:
            raise ValueError(f"Sequência duplicada na compra '{ci.purchase_id}'.")
        cc_inst_keys.add(k)
        if ci.amount_cents <= 0 or not (0 <= ci.historical_paid_cents <= ci.amount_cents):
            raise ValueError(f"Parcela de cartão '{ci.id}' possui valor inválido.")
        check_bounds(ci.amount_cents, f"Parcela '{ci.id}'")
        insts_by_purchase[ci.purchase_id].append(ci)

    for pid, clist in insts_by_purchase.items():
        purchase = purchases_by_id.get(pid)
        if purchase is not None and sum(i.amount_cents for i in clist) != purchase.total_cents:
            raise ValueError(f"Soma das parcelas diverge do total da compra '{pid}'.")

    for ip in snapshot.invoice_payments:
        if ip.invoice_id not in invoice_ids or ip.account_id not in account_ids or ip.cash_transaction_id not in tx_ids:
            raise ValueError(f"Pagamento de fatura '{ip.id}' possui referência inválida.")
        if ip.amount_cents <= 0:
            raise ValueError(f"Pagamento de fatura '{ip.id}' possui valor inválido.")
        check_bounds(ip.amount_cents, f"Pagamento de fatura '{ip.id}'")

    for alloc in snapshot.invoice_allocations:
        if alloc.payment_id not in inv_pay_ids or alloc.installment_id not in cc_inst_ids:
            raise ValueError(f"Alocação '{alloc.id}' possui referência inválida.")
        if alloc.amount_cents <= 0:
            raise ValueError(f"Alocação '{alloc.id}' possui valor inválido.")

    cc_ant_ids = {x.id for x in snapshot.credit_installment_anticipations}
    loan_ant_ids = {x.id for x in snapshot.loan_installment_anticipations}

    for ca in snapshot.credit_adjustments:
        if ca.purchase_id not in purchase_ids or ca.invoice_id not in invoice_ids:
            raise ValueError(f"Estorno '{ca.id}' possui referência inválida.")
        if ca.installment_id is not None and ca.installment_id not in cc_inst_ids:
            raise ValueError(f"Ajuste '{ca.id}' referencia parcela inexistente.")
        if ca.anticipation_id is not None and ca.anticipation_id not in cc_ant_ids:
            raise ValueError(f"Ajuste '{ca.id}' referencia antecipação inexistente.")
        if ca.amount_cents <= 0:
            raise ValueError(f"Estorno '{ca.id}' possui valor inválido.")
        check_bounds(ca.amount_cents, f"Estorno '{ca.id}'")

    for ant in snapshot.credit_installment_anticipations:
        if ant.purchase_id not in purchase_ids or ant.card_id not in card_ids or ant.target_invoice_id not in invoice_ids:
            raise ValueError(f"Antecipação de cartão '{ant.id}' possui referência inválida.")
        if ant.nominal_total_cents <= 0 or not (0 <= ant.discount_cents <= ant.nominal_total_cents):
            raise ValueError(f"Antecipação de cartão '{ant.id}' possui valores inválidos.")
        if ant.net_total_cents != ant.nominal_total_cents - ant.discount_cents:
            raise ValueError(f"Antecipação de cartão '{ant.id}' possui valor líquido inconsistente.")
        check_bounds(ant.nominal_total_cents, f"Antecipação '{ant.id}'")

    cc_ant_item_keys: set[tuple[str, str]] = set()
    for it in snapshot.credit_installment_anticipation_items:
        if (
            it.anticipation_id not in cc_ant_ids
            or it.installment_id not in cc_inst_ids
            or it.from_invoice_id not in invoice_ids
            or it.to_invoice_id not in invoice_ids
        ):
            raise ValueError(f"Item de antecipação de cartão '{it.id}' possui referência inválida.")
        k = (it.anticipation_id, it.installment_id)
        if k in cc_ant_item_keys:
            raise ValueError(f"Parcela duplicada na antecipação de cartão '{it.anticipation_id}'.")
        cc_ant_item_keys.add(k)
        if it.nominal_amount_cents <= 0 or not (0 <= it.discount_allocated_cents <= it.nominal_amount_cents):
            raise ValueError(f"Item de antecipação de cartão '{it.id}' possui valores inválidos.")
        if it.net_amount_cents != it.nominal_amount_cents - it.discount_allocated_cents:
            raise ValueError(f"Item de antecipação de cartão '{it.id}' possui valor líquido inconsistente.")
        check_bounds(it.nominal_amount_cents, f"Item de antecipação '{it.id}'")

    for loan in snapshot.loans:
        if loan.total_contracted_cents <= 0 or loan.installment_count < 1:
            raise ValueError(f"Empréstimo '{loan.id}' inválido.")
        check_bounds(loan.total_contracted_cents, f"Empréstimo '{loan.id}'")
        if loan.principal_cents is not None:
            if loan.principal_cents <= 0:
                raise ValueError(f"Principal do empréstimo '{loan.id}' inválido.")
            check_bounds(loan.principal_cents, f"Principal '{loan.id}'")
        if loan.received_account_id is not None and loan.received_account_id not in account_ids:
            raise ValueError(f"Conta recebedora inexistente no empréstimo '{loan.id}'.")
        if loan.default_payer_account_id is not None and loan.default_payer_account_id not in account_ids:
            raise ValueError(f"Conta pagadora inexistente no empréstimo '{loan.id}'.")
        if loan.disbursement_transaction_id is not None and loan.disbursement_transaction_id not in tx_ids:
            raise ValueError(f"Lançamento de entrada inexistente no empréstimo '{loan.id}'.")

    loan_inst_keys: set[tuple[str, int]] = set()
    for li in snapshot.loan_installments:
        if li.loan_id not in loan_ids or li.amount_cents <= 0 or not (0 <= li.historical_paid_cents <= li.amount_cents):
            raise ValueError(f"Parcela de empréstimo '{li.id}' inválida.")
        k = (li.loan_id, li.sequence)
        if k in loan_inst_keys:
            raise ValueError(f"Sequência duplicada no empréstimo '{li.loan_id}'.")
        loan_inst_keys.add(k)
        check_bounds(li.amount_cents, f"Parcela de empréstimo '{li.id}'")

    for lp in snapshot.loan_payments:
        if lp.installment_id not in loan_inst_ids or lp.account_id not in account_ids or lp.cash_transaction_id not in tx_ids:
            raise ValueError(f"Pagamento de empréstimo '{lp.id}' possui referência inválida.")
        if lp.anticipation_id is not None and lp.anticipation_id not in loan_ant_ids:
            raise ValueError(f"Pagamento de empréstimo '{lp.id}' referencia antecipação inexistente.")
        if lp.amount_cents <= 0:
            raise ValueError(f"Pagamento de empréstimo '{lp.id}' inválido.")
        check_bounds(lp.amount_cents, f"Pagamento de empréstimo '{lp.id}'")

    for la in snapshot.loan_adjustments:
        if la.loan_id not in loan_ids or la.installment_id not in loan_inst_ids:
            raise ValueError(f"Ajuste de empréstimo '{la.id}' possui referência inválida.")
        if la.anticipation_id is not None and la.anticipation_id not in loan_ant_ids:
            raise ValueError(f"Ajuste de empréstimo '{la.id}' referencia antecipação inexistente.")
        if la.reduction_cents <= 0:
            raise ValueError(f"Ajuste de empréstimo '{la.id}' possui redução inválida.")
        check_bounds(la.reduction_cents, f"Ajuste de empréstimo '{la.id}'")

    for lant in snapshot.loan_installment_anticipations:
        if lant.loan_id not in loan_ids or lant.account_id not in account_ids:
            raise ValueError(f"Antecipação de empréstimo '{lant.id}' possui referência inválida.")
        if lant.nominal_total_cents <= 0 or lant.actual_pay_cents <= 0 or lant.actual_pay_cents > lant.nominal_total_cents:
            raise ValueError(f"Antecipação de empréstimo '{lant.id}' possui valores inválidos.")
        if lant.discount_cents != lant.nominal_total_cents - lant.actual_pay_cents:
            raise ValueError(f"Antecipação de empréstimo '{lant.id}' possui desconto inconsistente.")
        check_bounds(lant.nominal_total_cents, f"Antecipação de empréstimo '{lant.id}'")

    loan_ant_item_keys: set[tuple[str, str]] = set()
    for lit in snapshot.loan_installment_anticipation_items:
        if lit.anticipation_id not in loan_ant_ids or lit.installment_id not in loan_inst_ids:
            raise ValueError(f"Item de antecipação de empréstimo '{lit.id}' possui referência inválida.")
        k = (lit.anticipation_id, lit.installment_id)
        if k in loan_ant_item_keys:
            raise ValueError(f"Parcela duplicada na antecipação de empréstimo '{lit.anticipation_id}'.")
        loan_ant_item_keys.add(k)
        if lit.nominal_remaining_cents <= 0 or lit.paid_cents < 0 or lit.discount_cents < 0:
            raise ValueError(f"Item de antecipação de empréstimo '{lit.id}' possui valores inválidos.")
        if lit.paid_cents + lit.discount_cents != lit.nominal_remaining_cents:
            raise ValueError(f"Item de antecipação de empréstimo '{lit.id}' possui soma inconsistente.")
        check_bounds(lit.nominal_remaining_cents, f"Item de antecipação de empréstimo '{lit.id}'")

    for rule in snapshot.recurring_rules:
        if rule.category_id not in category_ids or rule.expected_amount_cents <= 0:
            raise ValueError(f"Recorrência '{rule.id}' inválida.")
        check_bounds(rule.expected_amount_cents, f"Recorrência '{rule.id}'")
        if rule.interval_value < 1:
            raise ValueError(f"Intervalo da recorrência '{rule.id}' inválido.")
        if rule.end_date is not None and rule.end_date < rule.start_date:
            raise ValueError(f"Data final inválida na recorrência '{rule.id}'.")
        if rule.payment_method == RecurringPaymentMethod.ACCOUNT:
            if rule.account_id is None or rule.account_id not in account_ids:
                raise ValueError(f"Conta inexistente na recorrência '{rule.id}'.")
        else:
            if rule.card_id is None or rule.card_id not in card_ids:
                raise ValueError(f"Cartão inexistente na recorrência '{rule.id}'.")
        if rule.schedule_mode == RecurringScheduleMode.NTH_BUSINESS_DAY:
            if rule.business_day_index is None or not (1 <= rule.business_day_index <= 23):
                raise ValueError(f"Índice de dia útil inválido na recorrência '{rule.id}'.")

    occ_keys: set[tuple[str, date]] = set()
    for occ in snapshot.recurring_occurrences:
        if occ.rule_id not in rule_ids or occ.planned_amount_cents <= 0:
            raise ValueError(f"Ocorrência '{occ.id}' inválida.")
        k = (occ.rule_id, occ.planned_date)
        if k in occ_keys:
            raise ValueError(f"Ocorrência duplicada para regra '{occ.rule_id}' na data {occ.planned_date}.")
        occ_keys.add(k)
        check_bounds(occ.planned_amount_cents, f"Ocorrência '{occ.id}'")

    budget_keys: set[tuple[str, YearMonth]] = set()
    for b in snapshot.budgets:
        if b.category_id not in category_ids or b.limit_cents <= 0:
            raise ValueError(f"Orçamento '{b.id}' inválido.")
        k = (b.category_id, b.year_month)
        if k in budget_keys:
            raise ValueError(f"Orçamento duplicado para categoria '{b.category_id}' em {b.year_month}.")
        budget_keys.add(k)
        if not (1 <= b.warning_threshold_percent <= 100 and b.exceeded_threshold_percent >= b.warning_threshold_percent):
            raise ValueError(f"Limiares inválidos no orçamento '{b.id}'.")
        check_bounds(b.limit_cents, f"Orçamento '{b.id}'")

    for goal in snapshot.goals:
        if goal.target_cents <= 0:
            raise ValueError(f"Meta '{goal.id}' inválida.")
        check_bounds(goal.target_cents, f"Meta '{goal.id}'")

    for ev in snapshot.goal_reservation_events:
        if ev.goal_id not in goal_ids or ev.account_id not in account_ids:
            raise ValueError(f"Reserva '{ev.id}' possui referência inválida.")
        if ev.linked_transfer_id is not None and ev.linked_transfer_id not in transfer_ids:
            raise ValueError(f"Reserva '{ev.id}' referencia transferência inexistente.")
        if ev.signed_amount_cents == 0:
            raise ValueError(f"Reserva '{ev.id}' com valor zero.")
        check_bounds(ev.signed_amount_cents, f"Reserva '{ev.id}'")


def snapshot_to_backup_payload_v1(snapshot: FinanceSnapshot) -> dict[str, Any]:
    return {
        "accounts": [
            {
                "id": a.id,
                "name": a.name,
                "type": a.type.value,
                "openingBalanceCents": a.opening_balance_cents,
                "openingDate": a.opening_date.isoformat(),
                "colorHex": a.color_hex,
                "iconName": a.icon_name,
                "archived": a.archived,
                "createdAt": _to_epoch_millis(a.created_at),
                "updatedAt": _to_epoch_millis(a.updated_at),
            }
            for a in snapshot.accounts
        ],
        "creditCards": [
            {
                "id": c.id,
                "accountId": c.account_id,
                "name": c.name,
                "limitCents": c.limit_cents,
                "closingDay": c.closing_day,
                "dueDay": c.due_day,
                "colorHex": c.color_hex,
                "archived": c.archived,
                "createdAt": _to_epoch_millis(c.created_at),
                "updatedAt": _to_epoch_millis(c.updated_at),
            }
            for c in snapshot.credit_cards
        ],
        "categories": [
            {
                "id": c.id,
                "type": c.type.value,
                "name": c.name,
                "colorHex": c.color_hex,
                "iconName": c.icon_name,
                "archived": c.archived,
                "createdAt": _to_epoch_millis(c.created_at),
                "updatedAt": _to_epoch_millis(c.updated_at),
            }
            for c in snapshot.categories
        ],
        "transactions": [
            {
                "id": t.id,
                "type": t.type.value,
                "direction": t.direction.value,
                "description": t.description,
                "amountCents": t.amount_cents,
                "categoryId": t.category_id,
                "detail": t.detail,
                "date": t.date.isoformat(),
                "time": t.time.isoformat() if t.time else None,
                "note": t.note,
                "accountId": t.account_id,
                "sourceType": t.source_type,
                "sourceId": t.source_id,
                "createdAt": _to_epoch_millis(t.created_at),
                "updatedAt": _to_epoch_millis(t.updated_at),
            }
            for t in snapshot.transactions
        ],
        "transfers": [
            {
                "id": tr.id,
                "fromAccountId": tr.from_account_id,
                "toAccountId": tr.to_account_id,
                "amountCents": tr.amount_cents,
                "date": tr.date.isoformat(),
                "time": tr.time.isoformat() if tr.time else None,
                "note": tr.note,
                "outTransactionId": tr.out_transaction_id,
                "inTransactionId": tr.in_transaction_id,
                "createdAt": _to_epoch_millis(tr.created_at),
                "updatedAt": _to_epoch_millis(tr.updated_at),
            }
            for tr in snapshot.transfers
        ],
        "creditPurchases": [
            {
                "id": p.id,
                "cardId": p.card_id,
                "categoryId": p.category_id,
                "description": p.description,
                "detail": p.detail,
                "totalCents": p.total_cents,
                "date": p.date.isoformat(),
                "time": p.time.isoformat() if p.time else None,
                "installmentCount": p.installment_count,
                "firstCycle": str(p.first_cycle),
                "historicalPaidCount": p.historical_paid_count,
                "note": p.note,
                "createdAt": _to_epoch_millis(p.created_at),
                "updatedAt": _to_epoch_millis(p.updated_at),
            }
            for p in snapshot.credit_purchases
        ],
        "invoices": [
            {
                "id": i.id,
                "cardId": i.card_id,
                "cycle": str(i.cycle),
                "closingDate": i.closing_date.isoformat(),
                "dueDate": i.due_date.isoformat(),
                "createdAt": _to_epoch_millis(i.created_at),
                "updatedAt": _to_epoch_millis(i.updated_at),
            }
            for i in snapshot.invoices
        ],
        "creditInstallments": [
            {
                "id": ci.id,
                "purchaseId": ci.purchase_id,
                "invoiceId": ci.invoice_id,
                "sequence": ci.sequence,
                "amountCents": ci.amount_cents,
                "historicalPaidCents": ci.historical_paid_cents,
                "createdAt": _to_epoch_millis(ci.created_at),
                "updatedAt": _to_epoch_millis(ci.updated_at),
            }
            for ci in snapshot.credit_installments
        ],
        "invoicePayments": [
            {
                "id": ip.id,
                "invoiceId": ip.invoice_id,
                "accountId": ip.account_id,
                "amountCents": ip.amount_cents,
                "date": ip.date.isoformat(),
                "time": ip.time.isoformat() if ip.time else None,
                "cashTransactionId": ip.cash_transaction_id,
                "note": ip.note,
                "createdAt": _to_epoch_millis(ip.created_at),
                "updatedAt": _to_epoch_millis(ip.updated_at),
            }
            for ip in snapshot.invoice_payments
        ],
        "invoiceAllocations": [
            {
                "id": a.id,
                "paymentId": a.payment_id,
                "installmentId": a.installment_id,
                "amountCents": a.amount_cents,
                "createdAt": _to_epoch_millis(a.created_at),
            }
            for a in snapshot.invoice_allocations
        ],
        "creditAdjustments": [
            {
                "id": ca.id,
                "purchaseId": ca.purchase_id,
                "invoiceId": ca.invoice_id,
                "installmentId": ca.installment_id,
                "anticipationId": ca.anticipation_id,
                "kind": ca.kind.value,
                "amountCents": ca.amount_cents,
                "date": ca.date.isoformat(),
                "reason": ca.reason,
                "createdAt": _to_epoch_millis(ca.created_at),
                "updatedAt": _to_epoch_millis(ca.updated_at),
            }
            for ca in snapshot.credit_adjustments
        ],
        "creditInstallmentAnticipations": [
            {
                "id": a.id,
                "purchaseId": a.purchase_id,
                "cardId": a.card_id,
                "targetInvoiceId": a.target_invoice_id,
                "targetCycle": str(a.target_cycle),
                "date": a.date.isoformat(),
                "nominalTotalCents": a.nominal_total_cents,
                "discountCents": a.discount_cents,
                "netTotalCents": a.net_total_cents,
                "note": a.note,
                "status": a.status.value,
                "reversedAt": _to_epoch_millis(a.reversed_at) if a.reversed_at else None,
                "reversalReason": a.reversal_reason,
                "createdAt": _to_epoch_millis(a.created_at),
                "updatedAt": _to_epoch_millis(a.updated_at),
            }
            for a in snapshot.credit_installment_anticipations
        ],
        "creditInstallmentAnticipationItems": [
            {
                "id": it.id,
                "anticipationId": it.anticipation_id,
                "installmentId": it.installment_id,
                "sequence": it.sequence,
                "fromInvoiceId": it.from_invoice_id,
                "fromCycle": str(it.from_cycle),
                "toInvoiceId": it.to_invoice_id,
                "toCycle": str(it.to_cycle),
                "nominalAmountCents": it.nominal_amount_cents,
                "discountAllocatedCents": it.discount_allocated_cents,
                "netAmountCents": it.net_amount_cents,
                "createdAt": _to_epoch_millis(it.created_at),
            }
            for it in snapshot.credit_installment_anticipation_items
        ],
        "loans": [
            {
                "id": l.id,
                "lender": l.lender,
                "name": l.name,
                "principalCents": l.principal_cents,
                "totalContractedCents": l.total_contracted_cents,
                "interestAndFeesCents": l.interest_and_fees_cents,
                "date": l.date.isoformat(),
                "time": l.time.isoformat() if l.time else None,
                "receivedAccountId": l.received_account_id,
                "defaultPayerAccountId": l.default_payer_account_id,
                "installmentCount": l.installment_count,
                "historicalPaidCount": l.historical_paid_count,
                "isPreexisting": l.is_preexisting,
                "note": l.note,
                "disbursementTransactionId": l.disbursement_transaction_id,
                "createdAt": _to_epoch_millis(l.created_at),
                "updatedAt": _to_epoch_millis(l.updated_at),
            }
            for l in snapshot.loans
        ],
        "loanInstallments": [
            {
                "id": li.id,
                "loanId": li.loan_id,
                "sequence": li.sequence,
                "dueDate": li.due_date.isoformat(),
                "amountCents": li.amount_cents,
                "historicalPaidCents": li.historical_paid_cents,
                "createdAt": _to_epoch_millis(li.created_at),
                "updatedAt": _to_epoch_millis(li.updated_at),
            }
            for li in snapshot.loan_installments
        ],
        "loanPayments": [
            {
                "id": lp.id,
                "installmentId": lp.installment_id,
                "accountId": lp.account_id,
                "anticipationId": lp.anticipation_id,
                "settlementGroupId": lp.settlement_group_id,
                "amountCents": lp.amount_cents,
                "date": lp.date.isoformat(),
                "time": lp.time.isoformat() if lp.time else None,
                "cashTransactionId": lp.cash_transaction_id,
                "note": lp.note,
                "createdAt": _to_epoch_millis(lp.created_at),
                "updatedAt": _to_epoch_millis(lp.updated_at),
            }
            for lp in snapshot.loan_payments
        ],
        "loanAdjustments": [
            {
                "id": la.id,
                "loanId": la.loan_id,
                "installmentId": la.installment_id,
                "anticipationId": la.anticipation_id,
                "settlementGroupId": la.settlement_group_id,
                "reductionCents": la.reduction_cents,
                "date": la.date.isoformat(),
                "reason": la.reason,
                "createdAt": _to_epoch_millis(la.created_at),
                "updatedAt": _to_epoch_millis(la.updated_at),
            }
            for la in snapshot.loan_adjustments
        ],
        "loanInstallmentAnticipations": [
            {
                "id": a.id,
                "loanId": a.loan_id,
                "accountId": a.account_id,
                "date": a.date.isoformat(),
                "time": a.time.isoformat() if a.time else None,
                "nominalTotalCents": a.nominal_total_cents,
                "actualPayCents": a.actual_pay_cents,
                "discountCents": a.discount_cents,
                "note": a.note,
                "status": a.status.value,
                "reversedAt": _to_epoch_millis(a.reversed_at) if a.reversed_at else None,
                "reversalReason": a.reversal_reason,
                "createdAt": _to_epoch_millis(a.created_at),
                "updatedAt": _to_epoch_millis(a.updated_at),
            }
            for a in snapshot.loan_installment_anticipations
        ],
        "loanInstallmentAnticipationItems": [
            {
                "id": it.id,
                "anticipationId": it.anticipation_id,
                "installmentId": it.installment_id,
                "sequence": it.sequence,
                "dueDate": it.due_date.isoformat(),
                "nominalRemainingCents": it.nominal_remaining_cents,
                "paidCents": it.paid_cents,
                "discountCents": it.discount_cents,
                "paymentId": it.payment_id,
                "cashTransactionId": it.cash_transaction_id,
                "adjustmentId": it.adjustment_id,
                "createdAt": _to_epoch_millis(it.created_at),
            }
            for it in snapshot.loan_installment_anticipation_items
        ],
        "recurringRules": [
            {
                "id": r.id,
                "type": r.type.value,
                "paymentMethod": r.payment_method.value,
                "description": r.description,
                "expectedAmountCents": r.expected_amount_cents,
                "categoryId": r.category_id,
                "detail": r.detail,
                "accountId": r.account_id,
                "cardId": r.card_id,
                "frequency": r.frequency.value,
                "intervalValue": r.interval_value,
                "startDate": r.start_date.isoformat(),
                "endDate": r.end_date.isoformat() if r.end_date else None,
                "active": r.active,
                "note": r.note,
                "scheduleMode": r.schedule_mode.value,
                "businessDayAdjustment": r.business_day_adjustment.value,
                "businessDayIndex": r.business_day_index,
                "holidayCalendar": r.holiday_calendar.value,
                "createdAt": _to_epoch_millis(r.created_at),
                "updatedAt": _to_epoch_millis(r.updated_at),
            }
            for r in snapshot.recurring_rules
        ],
        "recurringOccurrences": [
            {
                "id": o.id,
                "ruleId": o.rule_id,
                "plannedDate": o.planned_date.isoformat(),
                "effectiveDate": o.effective_date.isoformat(),
                "plannedAmountCents": o.planned_amount_cents,
                "status": o.status.value,
                "realizedSourceType": o.realized_source_type,
                "realizedSourceId": o.realized_source_id,
                "overrideDescription": o.override_description,
                "overrideNote": o.override_note,
                "createdAt": _to_epoch_millis(o.created_at),
                "updatedAt": _to_epoch_millis(o.updated_at),
            }
            for o in snapshot.recurring_occurrences
        ],
        "budgets": [
            {
                "id": b.id,
                "categoryId": b.category_id,
                "yearMonth": str(b.year_month),
                "limitCents": b.limit_cents,
                "warningThresholdPercent": b.warning_threshold_percent,
                "exceededThresholdPercent": b.exceeded_threshold_percent,
                "repeatFollowingMonths": b.repeat_following_months,
                "createdAt": _to_epoch_millis(b.created_at),
                "updatedAt": _to_epoch_millis(b.updated_at),
            }
            for b in snapshot.budgets
        ],
        "goals": [
            {
                "id": g.id,
                "name": g.name,
                "targetCents": g.target_cents,
                "deadline": g.deadline.isoformat() if g.deadline else None,
                "colorHex": g.color_hex,
                "iconName": g.icon_name,
                "state": g.state.value,
                "note": g.note,
                "createdAt": _to_epoch_millis(g.created_at),
                "updatedAt": _to_epoch_millis(g.updated_at),
            }
            for g in snapshot.goals
        ],
        "goalReservationEvents": [
            {
                "id": e.id,
                "goalId": e.goal_id,
                "accountId": e.account_id,
                "signedAmountCents": e.signed_amount_cents,
                "date": e.date.isoformat(),
                "note": e.note,
                "linkedTransferId": e.linked_transfer_id,
                "createdAt": _to_epoch_millis(e.created_at),
            }
            for e in snapshot.goal_reservation_events
        ],
        "reminderPreferences": [
            {
                "id": p.id,
                "type": p.type.value,
                "enabled": p.enabled,
                "daysBefore": p.days_before,
                "preferredHour": p.preferred_hour,
                "preferredMinute": p.preferred_minute,
                "updatedAt": _to_epoch_millis(p.updated_at),
            }
            for p in snapshot.reminder_preferences
        ],
    }


def _parse_int_cents(val: Any) -> int:
    if isinstance(val, bool):
        raise ValueError("Valor monetário inválido.")
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        return int(val)
    raise ValueError("Valor monetário inválido (float não permitido).")


def _parse_opt_int_cents(val: Any) -> int | None:
    if val is None:
        return None
    return _parse_int_cents(val)


def _parse_ts(val: Any) -> datetime:
    if isinstance(val, int):
        return _from_epoch_millis(val)
    if isinstance(val, str):
        return datetime.fromisoformat(val.replace("Z", "+00:00"))
    raise ValueError("Timestamp inválido.")


def backup_payload_v1_to_snapshot(payload: dict[str, Any]) -> FinanceSnapshot:
    return FinanceSnapshot(
        accounts=tuple(
            Account(
                id=x["id"],
                name=x["name"],
                type=AccountType(x["type"]),
                opening_balance_cents=_parse_int_cents(x["openingBalanceCents"]),
                opening_date=date.fromisoformat(x["openingDate"]),
                color_hex=int(x["colorHex"]),
                icon_name=x["iconName"],
                archived=bool(x["archived"]),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("accounts", [])
        ),
        credit_cards=tuple(
            CreditCard(
                id=x["id"],
                account_id=x["accountId"],
                name=x["name"],
                limit_cents=_parse_opt_int_cents(x.get("limitCents")),
                closing_day=int(x["closingDay"]),
                due_day=int(x["dueDay"]),
                color_hex=int(x["colorHex"]),
                archived=bool(x["archived"]),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("categories", [])
        ),
        transactions=tuple(
            Transaction(
                id=x["id"],
                type=TransactionType(x["type"]),
                direction=CashFlowDirection(x["direction"]),
                description=x["description"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                category_id=x.get("categoryId"),
                detail=x.get("detail"),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                note=x.get("note"),
                account_id=x["accountId"],
                source_type=x.get("sourceType"),
                source_id=x.get("sourceId"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("transactions", [])
        ),
        transfers=tuple(
            Transfer(
                id=x["id"],
                from_account_id=x["fromAccountId"],
                to_account_id=x["toAccountId"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                note=x.get("note"),
                out_transaction_id=x["outTransactionId"],
                in_transaction_id=x["inTransactionId"],
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                total_cents=_parse_int_cents(x["totalCents"]),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                installment_count=int(x["installmentCount"]),
                first_cycle=YearMonth.parse(x["firstCycle"]),
                historical_paid_count=int(x["historicalPaidCount"]),
                note=x.get("note"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("invoices", [])
        ),
        credit_installments=tuple(
            CreditInstallment(
                id=x["id"],
                purchase_id=x["purchaseId"],
                invoice_id=x["invoiceId"],
                sequence=int(x["sequence"]),
                amount_cents=_parse_int_cents(x["amountCents"]),
                historical_paid_cents=_parse_int_cents(x["historicalPaidCents"]),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("creditInstallments", [])
        ),
        invoice_payments=tuple(
            InvoicePayment(
                id=x["id"],
                invoice_id=x["invoiceId"],
                account_id=x["accountId"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                cash_transaction_id=x["cashTransactionId"],
                note=x.get("note"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("invoicePayments", [])
        ),
        invoice_allocations=tuple(
            InvoiceAllocation(
                id=x["id"],
                payment_id=x["paymentId"],
                installment_id=x["installmentId"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                created_at=_parse_ts(x["createdAt"]),
            )
            for x in payload.get("invoiceAllocations", [])
        ),
        credit_adjustments=tuple(
            CreditAdjustment(
                id=x["id"],
                purchase_id=x["purchaseId"],
                invoice_id=x["invoiceId"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                date=date.fromisoformat(x["date"]),
                reason=x["reason"],
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                nominal_total_cents=_parse_int_cents(x["nominalTotalCents"]),
                discount_cents=_parse_int_cents(x["discountCents"]),
                net_total_cents=_parse_int_cents(x["netTotalCents"]),
                note=x.get("note"),
                status=AnticipationStatus(x["status"]),
                reversed_at=_parse_ts(x["reversedAt"]) if x.get("reversedAt") else None,
                reversal_reason=x.get("reversalReason"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                nominal_amount_cents=_parse_int_cents(x["nominalAmountCents"]),
                discount_allocated_cents=_parse_int_cents(x["discountAllocatedCents"]),
                net_amount_cents=_parse_int_cents(x["netAmountCents"]),
                created_at=_parse_ts(x["createdAt"]),
            )
            for x in payload.get("creditInstallmentAnticipationItems", [])
        ),
        loans=tuple(
            Loan(
                id=x["id"],
                lender=x["lender"],
                name=x["name"],
                principal_cents=_parse_opt_int_cents(x.get("principalCents")),
                total_contracted_cents=_parse_int_cents(x["totalContractedCents"]),
                interest_and_fees_cents=_parse_opt_int_cents(x.get("interestAndFeesCents")),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                received_account_id=x.get("receivedAccountId"),
                default_payer_account_id=x.get("defaultPayerAccountId"),
                installment_count=int(x["installmentCount"]),
                historical_paid_count=int(x["historicalPaidCount"]),
                is_preexisting=bool(x["isPreexisting"]),
                note=x.get("note"),
                disbursement_transaction_id=x.get("disbursementTransactionId"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("loans", [])
        ),
        loan_installments=tuple(
            LoanInstallment(
                id=x["id"],
                loan_id=x["loanId"],
                sequence=int(x["sequence"]),
                due_date=date.fromisoformat(x["dueDate"]),
                amount_cents=_parse_int_cents(x["amountCents"]),
                historical_paid_cents=_parse_int_cents(x["historicalPaidCents"]),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("loanInstallments", [])
        ),
        loan_payments=tuple(
            LoanPayment(
                id=x["id"],
                installment_id=x["installmentId"],
                account_id=x["accountId"],
                amount_cents=_parse_int_cents(x["amountCents"]),
                date=date.fromisoformat(x["date"]),
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                cash_transaction_id=x["cashTransactionId"],
                note=x.get("note"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                reduction_cents=_parse_int_cents(x["reductionCents"]),
                date=date.fromisoformat(x["date"]),
                reason=x["reason"],
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                time=time.fromisoformat(x["time"]) if x.get("time") else None,
                nominal_total_cents=_parse_int_cents(x["nominalTotalCents"]),
                actual_pay_cents=_parse_int_cents(x["actualPayCents"]),
                discount_cents=_parse_int_cents(x["discountCents"]),
                note=x.get("note"),
                status=AnticipationStatus(x["status"]),
                reversed_at=_parse_ts(x["reversedAt"]) if x.get("reversedAt") else None,
                reversal_reason=x.get("reversalReason"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                nominal_remaining_cents=_parse_int_cents(x["nominalRemainingCents"]),
                paid_cents=_parse_int_cents(x["paidCents"]),
                discount_cents=_parse_int_cents(x["discountCents"]),
                payment_id=x.get("paymentId"),
                cash_transaction_id=x.get("cashTransactionId"),
                adjustment_id=x.get("adjustmentId"),
                created_at=_parse_ts(x["createdAt"]),
            )
            for x in payload.get("loanInstallmentAnticipationItems", [])
        ),
        recurring_rules=tuple(
            RecurringRule(
                id=x["id"],
                type=CategoryType(x["type"]),
                payment_method=RecurringPaymentMethod(x["paymentMethod"]),
                description=x["description"],
                expected_amount_cents=_parse_int_cents(x["expectedAmountCents"]),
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
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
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
                planned_amount_cents=_parse_int_cents(x["plannedAmountCents"]),
                status=OccurrenceStatus(x["status"]),
                realized_source_type=x.get("realizedSourceType"),
                realized_source_id=x.get("realizedSourceId"),
                override_description=x.get("overrideDescription"),
                override_note=x.get("overrideNote"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("recurringOccurrences", [])
        ),
        budgets=tuple(
            Budget(
                id=x["id"],
                category_id=x["categoryId"],
                year_month=YearMonth.parse(x["yearMonth"]),
                limit_cents=_parse_int_cents(x["limitCents"]),
                warning_threshold_percent=int(x["warningThresholdPercent"]),
                exceeded_threshold_percent=int(x["exceededThresholdPercent"]),
                repeat_following_months=bool(x["repeatFollowingMonths"]),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("budgets", [])
        ),
        goals=tuple(
            Goal(
                id=x["id"],
                name=x["name"],
                target_cents=_parse_int_cents(x["targetCents"]),
                deadline=date.fromisoformat(x["deadline"]) if x.get("deadline") else None,
                color_hex=int(x["colorHex"]),
                icon_name=x["iconName"],
                state=GoalState(x["state"]),
                note=x.get("note"),
                created_at=_parse_ts(x["createdAt"]),
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("goals", [])
        ),
        goal_reservation_events=tuple(
            GoalReservationEvent(
                id=x["id"],
                goal_id=x["goalId"],
                account_id=x["accountId"],
                signed_amount_cents=_parse_int_cents(x["signedAmountCents"]),
                date=date.fromisoformat(x["date"]),
                note=x.get("note"),
                linked_transfer_id=x.get("linkedTransferId"),
                created_at=_parse_ts(x["createdAt"]),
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
                updated_at=_parse_ts(x["updatedAt"]),
            )
            for x in payload.get("reminderPreferences", [])
        ),
    )


class BackupCodec:
    """Android-compatible MY_FINANCE_BACKUP v1 codec (AES-256-GCM + PBKDF2WithHmacSHA256)."""

    @staticmethod
    def encode(
        snapshot: FinanceSnapshot,
        *,
        password: str | None,
        app_version: str,
        exported_at: datetime,
    ) -> bytes:
        validate_snapshot_integrity(snapshot)
        payload_dict = snapshot_to_backup_payload_v1(snapshot)
        payload_bytes = json.dumps(payload_dict, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        sha256 = _sha256_hex(payload_bytes)

        if password is not None and password != "":
            if len(password) < 6:
                raise ValueError("A senha de proteção do backup deve ter pelo menos 6 caracteres.")
            salt = os.urandom(16)
            iv = os.urandom(12)
            key = _derive_aes_key(password, salt, DEFAULT_KDF_ITERATIONS)
            ciphertext = AESGCM(key).encrypt(iv, payload_bytes, None)
            container: dict[str, Any] = {
                "format": BACKUP_FORMAT,
                "schemaVersion": CURRENT_BACKUP_SCHEMA_VERSION,
                "appVersion": app_version,
                "exportedAtEpochMillis": _to_epoch_millis(exported_at),
                "encrypted": True,
                "kdfAlgorithm": KDF_ALGORITHM,
                "kdfIterations": DEFAULT_KDF_ITERATIONS,
                "saltBase64": base64.b64encode(salt).decode("ascii"),
                "ivBase64": base64.b64encode(iv).decode("ascii"),
                "cipherAlgorithm": CIPHER_ALGORITHM,
                "ciphertextBase64": base64.b64encode(ciphertext).decode("ascii"),
                "payloadSha256": sha256,
                "plainPayload": None,
            }
        else:
            container = {
                "format": BACKUP_FORMAT,
                "schemaVersion": CURRENT_BACKUP_SCHEMA_VERSION,
                "appVersion": app_version,
                "exportedAtEpochMillis": _to_epoch_millis(exported_at),
                "encrypted": False,
                "kdfAlgorithm": None,
                "kdfIterations": None,
                "saltBase64": None,
                "ivBase64": None,
                "cipherAlgorithm": None,
                "ciphertextBase64": None,
                "payloadSha256": sha256,
                "plainPayload": payload_dict,
            }

        return json.dumps(container, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    @staticmethod
    def decode_and_validate(
        raw_bytes: bytes,
        *,
        password: str | None = None,
        timezone_name: str = "America/Sao_Paulo",
    ) -> BackupPreview:
        if not raw_bytes:
            raise ValueError("Arquivo de backup vazio.")
        if len(raw_bytes) > MAX_BACKUP_FILE_BYTES:
            raise ValueError("Arquivo de backup excede o tamanho máximo suportado (25 MB).")

        try:
            container = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Arquivo inválido ou não é um backup compatível do Meu App de Finanças.") from exc

        if not isinstance(container, dict) or container.get("format") != BACKUP_FORMAT:
            raise ValueError("Formato de arquivo não reconhecido.")

        schema_version = container.get("schemaVersion")
        if not isinstance(schema_version, int) or schema_version < 1:
            raise ValueError("Versão de backup inválida.")
        if schema_version > CURRENT_BACKUP_SCHEMA_VERSION:
            raise ValueError(
                f"Este backup foi gerado por uma versão mais recente (esquema v{schema_version}). Atualize antes de restaurar."
            )

        encrypted = bool(container.get("encrypted"))
        expected_sha = container.get("payloadSha256")

        if encrypted:
            if not password:
                raise ValueError("Este backup está protegido por senha. Informe a senha para continuar.")
            if container.get("kdfAlgorithm") != KDF_ALGORITHM or container.get("cipherAlgorithm") != CIPHER_ALGORITHM:
                raise ValueError("Algoritmo de criptografia não suportado.")
            try:
                salt = base64.b64decode(container["saltBase64"])
                iv = base64.b64decode(container["ivBase64"])
                ciphertext = base64.b64decode(container["ciphertextBase64"])
                iterations = int(container["kdfIterations"])
                key = _derive_aes_key(password, salt, iterations)
                plaintext_bytes = AESGCM(key).decrypt(iv, ciphertext, None)
            except Exception as exc:
                raise ValueError("Senha incorreta ou arquivo de backup adulterado/corrompido.") from exc

            if expected_sha is not None and _sha256_hex(plaintext_bytes) != expected_sha:
                raise ValueError("Falha na verificação de integridade (SHA-256). O arquivo pode estar corrompido.")
            payload_dict = json.loads(plaintext_bytes.decode("utf-8"))
        else:
            payload_dict = container.get("plainPayload")
            if not isinstance(payload_dict, dict):
                raise ValueError("Backup sem dados financeiros.")
            if expected_sha is not None:
                recomputed = _sha256_hex(
                    json.dumps(payload_dict, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                )
                if recomputed != expected_sha:
                    raise ValueError("Falha na verificação de integridade do backup. O arquivo foi modificado ou corrompido.")

        snapshot = backup_payload_v1_to_snapshot(payload_dict)
        validate_snapshot_integrity(snapshot)

        exported_at = _from_epoch_millis(int(container["exportedAtEpochMillis"]))
        ref_date = exported_at.astimezone(ZoneInfo(timezone_name)).date()
        consolidated = AccountBalanceEngine.compute_consolidated(snapshot, ref_date)

        return BackupPreview(
            schema_version=schema_version,
            app_version=str(container.get("appVersion", "")),
            exported_at=exported_at,
            encrypted=encrypted,
            total_size_bytes=len(raw_bytes),
            account_count=len(snapshot.accounts),
            category_count=len(snapshot.categories),
            transaction_count=len(snapshot.transactions),
            credit_card_count=len(snapshot.credit_cards),
            credit_purchase_count=len(snapshot.credit_purchases),
            loan_count=len(snapshot.loans),
            recurring_rule_count=len(snapshot.recurring_rules),
            budget_count=len(snapshot.budgets),
            goal_count=len(snapshot.goals),
            consolidated_balance_cents=consolidated.total_balance_cents,
            snapshot=snapshot,
        )

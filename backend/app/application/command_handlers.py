from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.snapshot_mapper import (
    load_consistent_snapshot,
    parse_opt_cents,
    parse_opt_time,
    serialize_entity,
)
from app.core.security import ensure_utc
from app.domain.dates import YearMonth, format_date_br, format_year_month_short
from app.domain.enums import (
    AccountType,
    AnticipationStatus,
    BusinessDayAdjustment,
    CashFlowDirection,
    CategoryType,
    CreditAdjustmentKind,
    GoalState,
    HolidayCalendar,
    InvoiceStatus,
    OccurrenceStatus,
    RecurringFrequency,
    RecurringPaymentMethod,
    RecurringScheduleMode,
    ReminderType,
    TransactionType,
)
from app.domain.finance.account_balance_engine import AccountBalanceEngine
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import CreditAdjustment, CreditInstallment, RecurringRule
from app.domain.finance.planning_engine import PlanningEngine
from app.domain.money import (
    MAX_CENTS,
    format_brl,
    is_custom_installment_distribution,
    is_within_monetary_bounds,
    parse_cents_string,
    split_installments,
)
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


class CommandValidationError(Exception):
    """Business validation failure -> status='rejected' (no financial change)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


class CommandSemanticConflictError(Exception):
    """Semantic state conflict -> status='conflict' (e.g., already confirmed occurrence)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        entity_refs: list[tuple[str, str]] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.entity_refs = entity_refs or []
        self.details = details


@dataclass
class MutationCollector:
    """Collects ordered canonical upserts and tombstones produced by a single command."""

    items: list[tuple[str, str, bool, dict[str, Any] | None]] = field(default_factory=list)

    def upsert(self, entity_type: str, rec: Any) -> None:
        self.items.append((entity_type, rec.id, False, serialize_entity(entity_type, rec)))

    def delete(self, entity_type: str, entity_id: str) -> None:
        self.items.append((entity_type, entity_id, True, None))


def _req_uuid(payload: dict[str, Any], key: str) -> str:
    raw = payload.get(key)
    if not isinstance(raw, str):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser UUID.")
    try:
        return str(uuid.UUID(raw))
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' não é um UUID válido.") from exc


def _opt_uuid(payload: dict[str, Any], key: str) -> str | None:
    raw = payload.get(key)
    if raw is None or raw == "":
        return None
    return _req_uuid(payload, key)


def _req_str(payload: dict[str, Any], key: str, *, max_len: int = 255) -> str:
    raw = payload.get(key)
    if not isinstance(raw, str) or not raw.strip():
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' é obrigatório.")
    clean = raw.strip()
    if len(clean) > max_len:
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' excede {max_len} caracteres.")
    return clean


def _opt_str(payload: dict[str, Any], key: str, *, max_len: int = 2000) -> str | None:
    raw = payload.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser texto.")
    clean = raw.strip()
    if not clean:
        return None
    if len(clean) > max_len:
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' excede {max_len} caracteres.")
    return clean


def _req_cents(payload: dict[str, Any], key: str, *, positive: bool = False) -> int:
    try:
        return parse_cents_string(payload.get(key), require_positive=positive)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"{key}: {exc}") from exc


def _opt_cents(payload: dict[str, Any], key: str, *, positive: bool = False) -> int | None:
    try:
        return parse_opt_cents(payload.get(key), require_positive=positive)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"{key}: {exc}") from exc


def _req_date(payload: dict[str, Any], key: str) -> date:
    raw = payload.get(key)
    if not isinstance(raw, str):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser data ISO YYYY-MM-DD.")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"Data inválida em '{key}'.") from exc


def _opt_date(payload: dict[str, Any], key: str) -> date | None:
    raw = payload.get(key)
    if raw is None or raw == "":
        return None
    return _req_date(payload, key)


def _req_ym(payload: dict[str, Any], key: str) -> YearMonth:
    raw = payload.get(key)
    if not isinstance(raw, str):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser YYYY-MM.")
    try:
        return YearMonth.parse(raw)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", str(exc)) from exc


def _req_strict_int(payload: dict[str, Any], key: str) -> int:
    raw = payload.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser um número inteiro.")
    return raw


def _opt_strict_int(payload: dict[str, Any], key: str, default: int = 0) -> int:
    if key not in payload or payload[key] is None:
        return default
    return _req_strict_int(payload, key)


def _opt_strict_bool(payload: dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in payload or payload[key] is None:
        return default
    raw = payload[key]
    if not isinstance(raw, bool):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser booleano (true/false).")
    return raw


def _opt_uuid_list(payload: dict[str, Any], key: str) -> list[str] | None:
    if key not in payload or payload[key] is None:
        return None
    raw = payload[key]
    if not isinstance(raw, list):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser uma lista de UUIDs.")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve conter apenas UUIDs em string.")
        try:
            out.append(str(uuid.UUID(item)))
        except ValueError as exc:
            raise CommandValidationError("VALIDATION_ERROR", f"UUID inválido em '{key}'.") from exc
    return out


def _opt_invoice_candidates(payload: dict[str, Any], key: str = "invoiceCandidates") -> dict[str, str]:
    if key not in payload or payload[key] is None:
        return {}
    raw = payload[key]
    if not isinstance(raw, list):
        raise CommandValidationError("VALIDATION_ERROR", f"Campo '{key}' deve ser uma lista de candidatos de fatura.")
    cands: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise CommandValidationError("VALIDATION_ERROR", f"Cada item de '{key}' deve ser um objeto {{cycle, id}}.")
        raw_cycle = item.get("cycle")
        raw_id = item.get("id")
        if not isinstance(raw_cycle, str) or not isinstance(raw_id, str):
            raise CommandValidationError("VALIDATION_ERROR", f"Cada item de '{key}' deve informar cycle e id válidos.")
        try:
            cycle_str = str(YearMonth.parse(raw_cycle))
            cand_uuid = str(uuid.UUID(raw_id))
        except ValueError as exc:
            raise CommandValidationError("VALIDATION_ERROR", f"Item inválido em '{key}': {exc}") from exc
        cands[cycle_str] = cand_uuid
    return cands


def _resolve_or_promote_category(
    db: Session,
    *,
    category_id: str,
    detail: str | None,
    promote: bool,
    promoted_category_id: str | None,
    expected_type: CategoryType,
    now: datetime,
    collector: MutationCollector,
) -> tuple[str, str | None]:
    resolved_cat_id = category_id
    resolved_detail = detail
    if promote and resolved_detail:
        existing_cats = db.scalars(select(CategoryRecord)).all()
        match = next(
            (
                c
                for c in existing_cats
                if not c.archived
                and c.type == expected_type.value
                and c.name.strip().lower() == resolved_detail.lower()
            ),
            None,
        )
        if match is not None:
            resolved_cat_id = match.id
        else:
            new_id = promoted_category_id or str(uuid.uuid4())
            if db.get(CategoryRecord, new_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "promotedCategoryId já existe.")
            new_cat = CategoryRecord(
                id=new_id,
                type=expected_type.value,
                name=resolved_detail,
                color_hex=0xFF0D9488 if expected_type == CategoryType.INCOME else 0xFFEA580C,
                icon_name="category",
                archived=False,
                created_at=now,
                updated_at=now,
            )
            db.add(new_cat)
            db.flush()
            collector.upsert("category", new_cat)
            resolved_cat_id = new_cat.id
        resolved_detail = None

    cat = db.get(CategoryRecord, resolved_cat_id)
    if cat is None:
        raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
    if cat.type != expected_type.value:
        raise CommandValidationError(
            "CATEGORY_TYPE_MISMATCH",
            "A categoria selecionada não corresponde ao tipo de lançamento.",
        )
    return resolved_cat_id, resolved_detail


def _recompute_invoice_allocations(
    db: Session,
    *,
    invoice_id: str,
    now: datetime,
    collector: MutationCollector,
) -> None:
    payments_recs = db.scalars(select(InvoicePaymentRecord).where(InvoicePaymentRecord.invoice_id == invoice_id)).all()
    payment_ids = [p.id for p in payments_recs]
    if payment_ids:
        old_allocs = db.scalars(
            select(InvoiceAllocationRecord).where(InvoiceAllocationRecord.payment_id.in_(payment_ids))
        ).all()
        for oa in old_allocs:
            oid = oa.id
            db.delete(oa)
            collector.delete("invoice_allocation", oid)
        db.flush()

    if not payments_recs:
        return

    snap = load_consistent_snapshot(db)
    new_allocs = CreditCardEngine.compute_deterministic_allocations(
        invoice_id=invoice_id,
        payments=[p for p in snap.invoice_payments if p.invoice_id == invoice_id],
        installments=[i for i in snap.credit_installments if i.invoice_id == invoice_id],
        purchases_by_id={p.id: p for p in snap.credit_purchases},
        adjustments=[a for a in snap.credit_adjustments if a.invoice_id == invoice_id],
        now=now,
    )
    for alloc in new_allocs:
        rec = InvoiceAllocationRecord(
            id=alloc.id,
            payment_id=alloc.payment_id,
            installment_id=alloc.installment_id,
            amount_cents=alloc.amount_cents,
            created_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("invoice_allocation", rec)


def _parse_opt_installment_amounts(
    payload: dict[str, Any],
    *,
    total_cents: int,
    installment_count: int,
) -> list[int] | None:
    if "installmentAmountsCents" not in payload:
        return None
    raw = payload["installmentAmountsCents"]
    if not isinstance(raw, list):
        raise CommandValidationError(
            "INVALID_INSTALLMENT_AMOUNTS",
            "installmentAmountsCents deve ser uma lista ordenada de valores inteiros em centavos (strings).",
        )
    if len(raw) != installment_count:
        raise CommandValidationError(
            "INVALID_INSTALLMENT_AMOUNTS_COUNT",
            f"Quantidade de installmentAmountsCents ({len(raw)}) deve ser igual a installmentCount ({installment_count}).",
            details={"expectedCount": installment_count, "actualCount": len(raw)},
        )
    parsed: list[int] = []
    for idx, item in enumerate(raw):
        try:
            cents = parse_cents_string(item, require_positive=True)
        except ValueError as exc:
            raise CommandValidationError(
                "INVALID_INSTALLMENT_AMOUNT",
                f"Parcela {idx + 1} inválida: {exc}",
                details={"sequence": idx + 1},
            ) from exc
        parsed.append(cents)
    actual_sum = sum(parsed)
    if actual_sum != total_cents:
        raise CommandValidationError(
            "INSTALLMENT_SUM_MISMATCH",
            "A soma dos valores das parcelas deve ser exatamente igual a totalCents.",
            details={
                "totalCents": str(total_cents),
                "installmentsSumCents": str(actual_sum),
                "differenceCents": str(actual_sum - total_cents),
            },
        )
    return parsed


def _create_installments_and_invoices(
    db: Session,
    *,
    purchase_id: str,
    card: CreditCardRecord,
    total_cents: int,
    installment_count: int,
    first_cycle: YearMonth,
    historical_paid_count: int,
    installment_ids: list[str] | None,
    invoice_candidates: dict[str, str],
    now: datetime,
    collector: MutationCollector,
    installment_amounts_cents: list[int] | None = None,
) -> None:
    preview = CreditCardEngine.preview_installments(
        total_cents=total_cents,
        installment_count=installment_count,
        first_cycle=first_cycle,
        closing_day=card.closing_day,
        due_day=card.due_day,
        historical_paid_count=historical_paid_count,
        installment_amounts_cents=installment_amounts_cents,
    )
    if installment_ids is not None and len(installment_ids) != len(preview):
        raise CommandValidationError(
            "VALIDATION_ERROR",
            "Quantidade de installmentIds deve coincidir com installmentCount.",
        )

    for idx, item in enumerate(preview):
        cycle_str = str(item.cycle)
        existing_inv = db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.card_id == card.id, InvoiceRecord.cycle == cycle_str)
        )
        if existing_inv is not None:
            invoice_id = existing_inv.id
        else:
            cand_id = invoice_candidates.get(cycle_str) or str(uuid.uuid4())
            if db.get(InvoiceRecord, cand_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"ID de fatura já existe: {cand_id}")
            new_inv = InvoiceRecord(
                id=cand_id,
                card_id=card.id,
                cycle=cycle_str,
                closing_date=item.closing_date,
                due_date=item.due_date,
                created_at=now,
                updated_at=now,
            )
            db.add(new_inv)
            db.flush()
            collector.upsert("invoice", new_inv)
            invoice_id = new_inv.id

        inst_id = installment_ids[idx] if installment_ids is not None else str(uuid.uuid4())
        if db.get(CreditInstallmentRecord, inst_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", f"ID de parcela já existe: {inst_id}")
        inst = CreditInstallmentRecord(
            id=inst_id,
            purchase_id=purchase_id,
            invoice_id=invoice_id,
            sequence=item.sequence,
            amount_cents=item.amount_cents,
            historical_paid_cents=item.amount_cents if item.is_historical_paid else 0,
            created_at=now,
            updated_at=now,
        )
        db.add(inst)
        db.flush()
        collector.upsert("credit_installment", inst)


def _recurring_rule_record_to_domain(rec: RecurringRuleRecord) -> RecurringRule:
    return RecurringRule(
        id=rec.id,
        type=CategoryType(rec.type),
        payment_method=RecurringPaymentMethod(rec.payment_method),
        description=rec.description,
        expected_amount_cents=rec.expected_amount_cents,
        category_id=rec.category_id,
        detail=rec.detail,
        account_id=rec.account_id,
        card_id=rec.card_id,
        frequency=RecurringFrequency(rec.frequency),
        interval_value=rec.interval_value,
        start_date=rec.start_date,
        end_date=rec.end_date,
        active=rec.active,
        note=rec.note,
        created_at=ensure_utc(rec.created_at),
        updated_at=ensure_utc(rec.updated_at),
        schedule_mode=RecurringScheduleMode(rec.schedule_mode or RecurringScheduleMode.FIXED_DAY.value),
        business_day_adjustment=BusinessDayAdjustment(
            rec.business_day_adjustment or BusinessDayAdjustment.NONE.value
        ),
        business_day_index=rec.business_day_index,
        holiday_calendar=HolidayCalendar(rec.holiday_calendar or HolidayCalendar.BR_NATIONAL.value),
    )


def _parse_recurring_calendar_policy(
    payload: dict[str, Any],
    freq: RecurringFrequency,
) -> tuple[RecurringScheduleMode, BusinessDayAdjustment, int | None, HolidayCalendar]:
    raw_mode = payload.get("scheduleMode") or RecurringScheduleMode.FIXED_DAY.value
    try:
        schedule_mode = RecurringScheduleMode(raw_mode)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"scheduleMode inválido: {raw_mode}") from exc

    raw_adj = payload.get("businessDayAdjustment") or BusinessDayAdjustment.NONE.value
    try:
        adjustment = BusinessDayAdjustment(raw_adj)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"businessDayAdjustment inválido: {raw_adj}") from exc

    raw_cal = payload.get("holidayCalendar") or HolidayCalendar.BR_NATIONAL.value
    try:
        holiday_calendar = HolidayCalendar(raw_cal)
    except ValueError as exc:
        raise CommandValidationError("VALIDATION_ERROR", f"holidayCalendar inválido: {raw_cal}") from exc

    raw_idx = payload.get("businessDayIndex")
    bd_index: int | None = None
    if schedule_mode in (RecurringScheduleMode.NTH_BUSINESS_DAY, RecurringScheduleMode.LAST_BUSINESS_DAY):
        if freq not in (RecurringFrequency.MONTHLY, RecurringFrequency.YEARLY):
            raise CommandValidationError(
                "VALIDATION_ERROR",
                "Recorrências por dia útil do mês só são suportadas nas frequências Mensal ou Anual.",
            )
        adjustment = BusinessDayAdjustment.NONE
        if schedule_mode == RecurringScheduleMode.NTH_BUSINESS_DAY:
            if raw_idx is None:
                raise CommandValidationError(
                    "VALIDATION_ERROR",
                    "Informe o número do dia útil (1 a 23) para recorrências por N-ésimo dia útil.",
                )
            try:
                bd_index = int(raw_idx)
            except (TypeError, ValueError) as exc:
                raise CommandValidationError("VALIDATION_ERROR", "businessDayIndex deve ser um número inteiro.") from exc
            if not (1 <= bd_index <= 23):
                raise CommandValidationError("VALIDATION_ERROR", "businessDayIndex deve estar entre 1 e 23.")
    else:
        bd_index = None

    return schedule_mode, adjustment, bd_index, holiday_calendar


def _resolve_auto_generate(payload: dict[str, Any], *, is_device_push: bool) -> bool:
    if "autoGenerateOccurrences" in payload and payload["autoGenerateOccurrences"] is not None:
        return bool(payload["autoGenerateOccurrences"])
    return not is_device_push


def _resolve_horizon_months(payload: dict[str, Any]) -> int:
    raw = payload.get("horizonMonths", PlanningEngine.DEFAULT_HORIZON_MONTHS)
    try:
        months = int(raw)
    except (TypeError, ValueError) as exc:
        raise CommandValidationError("VALIDATION_ERROR", "horizonMonths deve ser um inteiro.") from exc
    if not (1 <= months <= 36):
        raise CommandValidationError("VALIDATION_ERROR", "horizonMonths deve estar entre 1 e 36.")
    return months


def _generate_missing_occurrences_for_rule(
    db: Session,
    *,
    rule: RecurringRuleRecord,
    today: date,
    now: datetime,
    collector: MutationCollector,
    horizon_months: int = PlanningEngine.DEFAULT_HORIZON_MONTHS,
    range_start_override: date | None = None,
) -> int:
    if not rule.active:
        return 0
    dom_rule = _recurring_rule_record_to_domain(rule)
    horizon_end = PlanningEngine.compute_generation_horizon_end(dom_rule, today, horizon_months)
    gen_start = range_start_override or dom_rule.start_date
    planned_pairs = PlanningEngine.generate_planned_occurrences_in_range(
        dom_rule,
        gen_start,
        horizon_end,
        max_occurrences=PlanningEngine.MAX_MATERIALIZED_OCCURRENCES,
    )
    if not planned_pairs:
        return 0

    existing_dates = {
        o.planned_date
        for o in db.scalars(
            select(RecurringOccurrenceRecord).where(RecurringOccurrenceRecord.rule_id == rule.id)
        ).all()
    }
    created_count = 0
    for planned_dt, effective_dt in planned_pairs:
        if planned_dt in existing_dates:
            continue
        occ = RecurringOccurrenceRecord(
            id=str(uuid.uuid4()),
            rule_id=rule.id,
            planned_date=planned_dt,
            effective_date=effective_dt,
            planned_amount_cents=rule.expected_amount_cents,
            status=OccurrenceStatus.PLANNED.value,
            realized_source_type=None,
            realized_source_id=None,
            override_description=None,
            override_note=None,
            created_at=now,
            updated_at=now,
        )
        db.add(occ)
        db.flush()
        collector.upsert("recurring_occurrence", occ)
        existing_dates.add(planned_dt)
        created_count += 1
    return created_count


def evaluate_credit_anticipation_reversal_block(
    db: Session,
    ant: CreditInstallmentAnticipationRecord,
    today: date,
) -> tuple[str, str] | None:
    """
    Returns (error_code, message) if reversing a credit card installment anticipation is unsafe,
    or None if reversal is safe (ignoring closed-invoice confirmation, checked separately).
    """
    if ant.status != AnticipationStatus.ACTIVE.value:
        return ("ANTICIPATION_ALREADY_REVERSED", "Esta antecipação já foi revertida.")

    card = db.get(CreditCardRecord, ant.card_id)
    if card is None or card.archived:
        return (
            "ANTICIPATION_REVERSAL_BLOCKED_CARD_ARCHIVED",
            "O cartão vinculado está arquivado. Desarquive o cartão antes de desfazer a antecipação.",
        )

    items = db.scalars(
        select(CreditInstallmentAnticipationItemRecord)
        .where(CreditInstallmentAnticipationItemRecord.anticipation_id == ant.id)
        .order_by(CreditInstallmentAnticipationItemRecord.sequence.asc())
    ).all()
    if not items:
        return ("ANTICIPATION_INVALID", "Antecipação sem parcelas registradas.")

    target_has_payments = (
        db.scalar(
            select(InvoicePaymentRecord.id).where(InvoicePaymentRecord.invoice_id == ant.target_invoice_id).limit(1)
        )
        is not None
    )
    if target_has_payments:
        return (
            "ANTICIPATION_REVERSAL_BLOCKED_TARGET_INVOICE_PAID",
            "Não é possível desfazer a antecipação porque a fatura de destino já possui pagamentos registrados. Estorne os pagamentos primeiro.",
        )

    snap = load_consistent_snapshot(db)
    inv_summaries = {s.invoice.id: s for s in CreditCardEngine.build_invoice_summaries(snap, today)}

    anticipated_inst_ids = {it.installment_id for it in items}
    for it in items:
        inst = db.get(CreditInstallmentRecord, it.installment_id)
        if inst is None or inst.invoice_id != it.to_invoice_id:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_INSTALLMENT_MOVED",
                f"A parcela {it.sequence} não está mais na fatura de destino ({it.to_cycle}).",
            )
        if inst.historical_paid_cents > 0:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_HAS_PAYMENTS",
                f"A parcela {it.sequence} possui quitação histórica registrada.",
            )
        has_alloc = (
            db.scalar(
                select(InvoiceAllocationRecord.id)
                .where(InvoiceAllocationRecord.installment_id == inst.id)
                .limit(1)
            )
            is not None
        )
        if has_alloc:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_HAS_PAYMENTS",
                f"A parcela {it.sequence} já possui pagamentos de fatura alocados.",
            )

        from_inv = db.get(InvoiceRecord, it.from_invoice_id)
        if from_inv is None:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_ORIGIN_MISSING",
                f"A fatura de origem ({it.from_cycle}) não existe mais.",
            )
        origin_has_pay = (
            db.scalar(
                select(InvoicePaymentRecord.id).where(InvoicePaymentRecord.invoice_id == it.from_invoice_id).limit(1)
            )
            is not None
        )
        origin_sum = inv_summaries.get(it.from_invoice_id)
        if origin_has_pay or (origin_sum is not None and origin_sum.status == InvoiceStatus.PAID):
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_ORIGIN_INVOICE_PAID",
                f"A fatura de origem ({it.from_cycle}) já possui pagamento ou está quitada; não é seguro devolver a parcela {it.sequence}.",
            )

    # Check subsequent adjustments on target invoice for this purchase using canonical 2-pass engine
    other_adjs = db.scalars(
        select(CreditAdjustmentRecord).where(
            CreditAdjustmentRecord.purchase_id == ant.purchase_id,
            CreditAdjustmentRecord.invoice_id == ant.target_invoice_id,
        )
    ).all()
    external_adjs_recs = [a for a in other_adjs if a.anticipation_id != ant.id]
    for adj in external_adjs_recs:
        if adj.installment_id in anticipated_inst_ids:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS",
                "Existem estornos ou ajustes posteriores vinculados às parcelas antecipadas na fatura de destino.",
            )
    if external_adjs_recs:
        remaining_inst_recs = sorted(
            (
                i
                for i in db.scalars(
                    select(CreditInstallmentRecord).where(
                        CreditInstallmentRecord.purchase_id == ant.purchase_id,
                        CreditInstallmentRecord.invoice_id == ant.target_invoice_id,
                    )
                ).all()
                if i.id not in anticipated_inst_ids
            ),
            key=lambda i: (i.sequence, i.id),
        )
        remaining_inst_domain = [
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
            for r in remaining_inst_recs
        ]
        external_adjs_domain = [
            CreditAdjustment(
                id=a.id,
                purchase_id=a.purchase_id,
                invoice_id=a.invoice_id,
                amount_cents=a.amount_cents,
                date=a.date,
                reason=a.reason,
                created_at=ensure_utc(a.created_at),
                updated_at=ensure_utc(a.updated_at),
                kind=CreditAdjustmentKind(a.kind or CreditAdjustmentKind.REFUND.value),
                installment_id=a.installment_id,
                anticipation_id=a.anticipation_id,
            )
            for a in external_adjs_recs
        ]
        simulated_adj = CreditCardEngine._allocate_adjustments_to_invoice_installments(
            remaining_inst_domain, external_adjs_domain
        )
        absorbed_cents = sum(ref + disc for ref, disc in simulated_adj.values())
        external_total_cents = sum(a.amount_cents for a in external_adjs_domain)
        if absorbed_cents < external_total_cents:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS",
                "Existem estornos na fatura de destino cujo valor depende das parcelas antecipadas.",
            )
        for inst_d in remaining_inst_domain:
            ref, disc = simulated_adj.get(inst_d.id, (0, 0))
            if inst_d.amount_cents - (ref + disc) < inst_d.historical_paid_cents:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ADJUSTMENTS",
                    "Existem estornos na fatura de destino que exigiriam absorção pelas parcelas antecipadas.",
                )

    return None


def evaluate_loan_anticipation_reversal_block(
    db: Session,
    ant: LoanInstallmentAnticipationRecord,
) -> tuple[str, str] | None:
    """
    Returns (error_code, message) if reversing a partial loan anticipation is unsafe, or None if safe.
    """
    if ant.status != AnticipationStatus.ACTIVE.value:
        return ("ANTICIPATION_ALREADY_REVERSED", "Esta antecipação já foi revertida.")

    acc = db.get(AccountRecord, ant.account_id)
    if acc is None:
        return ("ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_MISSING", "A conta pagadora vinculada não foi encontrada.")
    if acc.archived:
        return (
            "ANTICIPATION_REVERSAL_BLOCKED_ACCOUNT_ARCHIVED",
            "A conta pagadora está arquivada. Desarquive a conta antes de desfazer a antecipação.",
        )

    items = db.scalars(
        select(LoanInstallmentAnticipationItemRecord)
        .where(LoanInstallmentAnticipationItemRecord.anticipation_id == ant.id)
        .order_by(LoanInstallmentAnticipationItemRecord.sequence.asc())
    ).all()
    if not items:
        return ("ANTICIPATION_INVALID", "Antecipação sem parcelas registradas.")

    ant_created = ensure_utc(ant.created_at)
    for it in items:
        inst = db.get(LoanInstallmentRecord, it.installment_id)
        if inst is None:
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_INCONSISTENT",
                f"A parcela {it.sequence} não foi encontrada.",
            )
        if it.payment_id is not None:
            pay = db.get(LoanPaymentRecord, it.payment_id)
            if pay is None or pay.anticipation_id != ant.id:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_INCONSISTENT",
                    f"O pagamento da parcela {it.sequence} foi alterado ou removido externamente.",
                )
            if it.cash_transaction_id is None or db.get(TransactionRecord, it.cash_transaction_id) is None:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_INCONSISTENT",
                    f"A transação de caixa da parcela {it.sequence} não foi encontrada.",
                )
        if it.adjustment_id is not None:
            adj = db.get(LoanAdjustmentRecord, it.adjustment_id)
            if adj is None or adj.anticipation_id != ant.id:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_INCONSISTENT",
                    f"O desconto da parcela {it.sequence} foi alterado ou removido externamente.",
                )
        # Check for subsequent independent payments or adjustments on the same installment
        for other_pay in db.scalars(
            select(LoanPaymentRecord).where(LoanPaymentRecord.installment_id == it.installment_id)
        ).all():
            if other_pay.anticipation_id != ant.id and ensure_utc(other_pay.created_at) >= ant_created:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY",
                    f"A parcela {it.sequence} possui pagamento posterior à antecipação.",
                )
        for other_adj in db.scalars(
            select(LoanAdjustmentRecord).where(LoanAdjustmentRecord.installment_id == it.installment_id)
        ).all():
            if other_adj.anticipation_id != ant.id and ensure_utc(other_adj.created_at) >= ant_created:
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY",
                    f"A parcela {it.sequence} possui ajuste posterior à antecipação.",
                )

    # Check loan-wide subsequent early full settlement or incompatible loan-level adjustments
    loan_inst_ids = list(
        db.scalars(select(LoanInstallmentRecord.id).where(LoanInstallmentRecord.loan_id == ant.loan_id)).all()
    )
    if loan_inst_ids:
        for other_pay in db.scalars(
            select(LoanPaymentRecord).where(LoanPaymentRecord.installment_id.in_(loan_inst_ids))
        ).all():
            if (
                other_pay.settlement_group_id is not None
                and other_pay.anticipation_id != ant.id
                and ensure_utc(other_pay.created_at) >= ant_created
            ):
                return (
                    "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY",
                    "Não é possível desfazer esta antecipação porque existe uma quitação antecipada integral posterior registrada neste empréstimo.",
                )
    for other_adj in db.scalars(
        select(LoanAdjustmentRecord).where(LoanAdjustmentRecord.loan_id == ant.loan_id)
    ).all():
        if (
            other_adj.anticipation_id != ant.id
            and (other_adj.settlement_group_id is not None or other_adj.anticipation_id is None)
            and ensure_utc(other_adj.created_at) >= ant_created
        ):
            return (
                "ANTICIPATION_REVERSAL_BLOCKED_SUBSEQUENT_ACTIVITY",
                "Não é possível desfazer esta antecipação porque existe uma quitação integral ou redução de dívida posterior incompatível neste empréstimo.",
            )

    return None


def _delete_credit_purchase_cascade(
    db: Session,
    *,
    purchase: CreditPurchaseRecord,
    collector: MutationCollector,
) -> None:
    insts = db.scalars(
        select(CreditInstallmentRecord).where(CreditInstallmentRecord.purchase_id == purchase.id)
    ).all()
    inst_ids = [i.id for i in insts]
    if inst_ids and db.scalar(
        select(InvoiceAllocationRecord.id).where(InvoiceAllocationRecord.installment_id.in_(inst_ids)).limit(1)
    ) is not None:
        raise CommandSemanticConflictError(
            "PURCHASE_HAS_PAYMENTS",
            "Não é possível remover ou reverter compra no cartão com pagamentos de fatura registrados. Estorne os pagamentos primeiro.",
            entity_refs=[("credit_purchase", purchase.id)],
        )
    ants = db.scalars(
        select(CreditInstallmentAnticipationRecord).where(
            CreditInstallmentAnticipationRecord.purchase_id == purchase.id
        )
    ).all()
    if any(a.status == AnticipationStatus.ACTIVE.value for a in ants):
        raise CommandSemanticConflictError(
            "PURCHASE_HAS_ACTIVE_ANTICIPATION",
            "Esta compra possui antecipação de parcelas ativa. Reverta a antecipação antes de excluir a compra.",
            entity_refs=[("credit_purchase", purchase.id)],
        )
    for adj in db.scalars(
        select(CreditAdjustmentRecord).where(CreditAdjustmentRecord.purchase_id == purchase.id)
    ).all():
        aid = adj.id
        db.delete(adj)
        collector.delete("credit_adjustment", aid)
    db.flush()
    for ant in ants:
        for ait in db.scalars(
            select(CreditInstallmentAnticipationItemRecord).where(
                CreditInstallmentAnticipationItemRecord.anticipation_id == ant.id
            )
        ).all():
            ait_id = ait.id
            db.delete(ait)
            collector.delete("credit_installment_anticipation_item", ait_id)
        db.flush()
        ant_id = ant.id
        db.delete(ant)
        collector.delete("credit_installment_anticipation", ant_id)
    db.flush()
    for inst in insts:
        iid = inst.id
        db.delete(inst)
        collector.delete("credit_installment", iid)
    db.flush()
    pid = purchase.id
    db.delete(purchase)
    db.flush()
    collector.delete("credit_purchase", pid)


def dispatch_command(
    db: Session,
    *,
    command: str,
    payload: dict[str, Any],
    today: date,
    now: datetime,
    is_device_push: bool = False,
) -> MutationCollector:
    collector = MutationCollector()

    # ==================== ACCOUNTS ====================
    if command == "account.create":
        acc_id = _req_uuid(payload, "id")
        if db.get(AccountRecord, acc_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Conta já existe.")
        name = _req_str(payload, "name", max_len=120)
        acc_type = AccountType(payload["type"])
        opening_balance = _req_cents(payload, "openingBalanceCents")
        opening_date = _req_date(payload, "openingDate")
        color_hex = int(payload["colorHex"])
        icon_name = _req_str(payload, "iconName", max_len=64)
        rec = AccountRecord(
            id=acc_id,
            name=name,
            type=acc_type.value,
            opening_balance_cents=opening_balance,
            opening_date=opening_date,
            color_hex=color_hex,
            icon_name=icon_name,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("account", rec)
        return collector

    if command == "account.update":
        acc_id = _req_uuid(payload, "id")
        rec = db.get(AccountRecord, acc_id)
        if rec is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        name = _req_str(payload, "name", max_len=120)
        acc_type = AccountType(payload["type"])
        opening_balance = _req_cents(payload, "openingBalanceCents")
        opening_date = _req_date(payload, "openingDate")
        earliest_tx_date = db.scalar(
            select(TransactionRecord.date)
            .where(TransactionRecord.account_id == acc_id)
            .order_by(TransactionRecord.date.asc())
            .limit(1)
        )
        if earliest_tx_date is not None and opening_date > earliest_tx_date:
            raise CommandValidationError(
                "OPENING_DATE_AFTER_TRANSACTIONS",
                f"Não é possível mover a data inicial para após o lançamento mais antigo ({format_date_br(earliest_tx_date)}).",
            )
        rec.name = name
        rec.type = acc_type.value
        rec.opening_balance_cents = opening_balance
        rec.opening_date = opening_date
        rec.color_hex = int(payload["colorHex"])
        rec.icon_name = _req_str(payload, "iconName", max_len=64)
        rec.updated_at = now
        db.flush()
        collector.upsert("account", rec)
        return collector

    if command == "account.archive":
        acc_id = _req_uuid(payload, "id")
        rec = db.get(AccountRecord, acc_id)
        if rec is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        snap = load_consistent_snapshot(db)
        acc_dom = next(a for a in snap.accounts if a.id == acc_id)
        balance = AccountBalanceEngine.compute_account_balance(acc_dom, snap, today)
        if balance != 0:
            raise CommandValidationError(
                "ACCOUNT_NON_ZERO_BALANCE",
                f"Para arquivar esta conta, transfira ou ajuste o saldo atual ({format_brl(balance)}) até zerar.",
            )
        reserved = AccountBalanceEngine.compute_reserved_for_account(acc_id, snap, today)
        if reserved != 0:
            raise CommandValidationError(
                "ACCOUNT_HAS_RESERVATIONS",
                "Libere ou realoque as reservas em metas vinculadas a esta conta antes de arquivá-la.",
            )
        active_cards = [c for c in snap.credit_cards if c.account_id == acc_id and not c.archived]
        if active_cards:
            raise CommandValidationError(
                "ACCOUNT_HAS_ACTIVE_CARDS",
                "Arquive ou vincule a outra conta os cartões ativos antes de arquivar.",
            )
        active_rules = [r for r in snap.recurring_rules if r.account_id == acc_id and r.active]
        if active_rules:
            raise CommandValidationError(
                "ACCOUNT_HAS_ACTIVE_RULES",
                "Pause ou reassocie as recorrências ativas vinculadas a esta conta antes de arquivar.",
            )
        rec.archived = True
        rec.updated_at = now
        db.flush()
        collector.upsert("account", rec)
        return collector

    if command == "account.unarchive":
        acc_id = _req_uuid(payload, "id")
        rec = db.get(AccountRecord, acc_id)
        if rec is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        rec.archived = False
        rec.updated_at = now
        db.flush()
        collector.upsert("account", rec)
        return collector

    if command == "account.reconcile":
        acc_id = _req_uuid(payload, "accountId")
        tx_id = _req_uuid(payload, "adjustmentTransactionId")
        informed_cents = _req_cents(payload, "informedBalanceCents")
        rec_date = _req_date(payload, "date")
        justification = _req_str(payload, "justification", max_len=500)
        if rec_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da conciliação não pode ser futura.")
        snap = load_consistent_snapshot(db)
        acc_dom = next((a for a in snap.accounts if a.id == acc_id), None)
        if acc_dom is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        if rec_date < acc_dom.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"A data do ajuste não pode ser anterior à data do saldo inicial ({format_date_br(acc_dom.opening_date)}).",
            )
        calculated = AccountBalanceEngine.compute_account_balance(acc_dom, snap, rec_date)
        diff = informed_cents - calculated
        if diff == 0:
            return collector
        abs_diff = abs(diff)
        if not is_within_monetary_bounds(abs_diff):
            raise CommandValidationError("MONEY_OUT_OF_BOUNDS", "Diferença de conciliação excede MAX_CENTS.")
        if db.get(TransactionRecord, tx_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "adjustmentTransactionId já existe.")
        tx = TransactionRecord(
            id=tx_id,
            type=TransactionType.BALANCE_ADJUSTMENT.value,
            direction=CashFlowDirection.IN.value if diff > 0 else CashFlowDirection.OUT.value,
            description="Ajuste de conciliação",
            amount_cents=abs_diff,
            category_id=None,
            detail=None,
            date=rec_date,
            time=None,
            note=justification,
            account_id=acc_id,
            source_type="RECONCILIATION",
            source_id=None,
            created_at=now,
            updated_at=now,
        )
        db.add(tx)
        db.flush()
        collector.upsert("transaction", tx)
        return collector

    # ==================== CATEGORIES ====================
    if command == "category.create":
        cat_id = _req_uuid(payload, "id")
        if db.get(CategoryRecord, cat_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Categoria já existe.")
        cat_type = CategoryType(payload["type"])
        name = _req_str(payload, "name", max_len=120)
        dup = next(
            (
                c
                for c in db.scalars(select(CategoryRecord)).all()
                if not c.archived and c.type == cat_type.value and c.name.strip().lower() == name.lower()
            ),
            None,
        )
        if dup is not None:
            raise CommandSemanticConflictError(
                "DUPLICATE_ACTIVE_CATEGORY",
                "Já existe uma categoria ativa com este nome.",
                entity_refs=[("category", dup.id)],
            )
        rec = CategoryRecord(
            id=cat_id,
            type=cat_type.value,
            name=name,
            color_hex=int(payload["colorHex"]),
            icon_name=_req_str(payload, "iconName", max_len=64),
            archived=False,
            created_at=now,
            updated_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("category", rec)
        return collector

    if command == "category.update":
        cat_id = _req_uuid(payload, "id")
        rec = db.get(CategoryRecord, cat_id)
        if rec is None:
            raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
        name = _req_str(payload, "name", max_len=120)
        dup = next(
            (
                c
                for c in db.scalars(select(CategoryRecord)).all()
                if c.id != cat_id and not c.archived and c.type == rec.type and c.name.strip().lower() == name.lower()
            ),
            None,
        )
        if dup is not None:
            raise CommandSemanticConflictError(
                "DUPLICATE_ACTIVE_CATEGORY",
                "Já existe outra categoria ativa com este nome.",
                entity_refs=[("category", dup.id)],
            )
        rec.name = name
        rec.color_hex = int(payload["colorHex"])
        rec.icon_name = _req_str(payload, "iconName", max_len=64)
        rec.updated_at = now
        db.flush()
        collector.upsert("category", rec)
        return collector

    if command == "category.archive":
        cat_id = _req_uuid(payload, "id")
        rec = db.get(CategoryRecord, cat_id)
        if rec is None:
            raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
        rec.archived = True
        rec.updated_at = now
        db.flush()
        collector.upsert("category", rec)
        return collector

    if command == "category.unarchive":
        cat_id = _req_uuid(payload, "id")
        rec = db.get(CategoryRecord, cat_id)
        if rec is None:
            raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
        dup = next(
            (
                c
                for c in db.scalars(select(CategoryRecord)).all()
                if c.id != cat_id
                and not c.archived
                and c.type == rec.type
                and c.name.strip().lower() == rec.name.strip().lower()
            ),
            None,
        )
        if dup is not None:
            raise CommandSemanticConflictError(
                "DUPLICATE_ACTIVE_CATEGORY",
                f"Já existe uma categoria ativa com o nome '{rec.name}'.",
                entity_refs=[("category", dup.id)],
            )
        rec.archived = False
        rec.updated_at = now
        db.flush()
        collector.upsert("category", rec)
        return collector

    if command == "category.delete":
        cat_id = _req_uuid(payload, "id")
        rec = db.get(CategoryRecord, cat_id)
        if rec is None:
            raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
        in_use = (
            db.scalar(select(TransactionRecord.id).where(TransactionRecord.category_id == cat_id).limit(1)) is not None
            or db.scalar(select(CreditPurchaseRecord.id).where(CreditPurchaseRecord.category_id == cat_id).limit(1)) is not None
            or db.scalar(select(RecurringRuleRecord.id).where(RecurringRuleRecord.category_id == cat_id).limit(1)) is not None
            or db.scalar(select(BudgetRecord.id).where(BudgetRecord.category_id == cat_id).limit(1)) is not None
        )
        if in_use:
            raise CommandValidationError(
                "CATEGORY_IN_USE",
                "Categoria referenciada por registros. Use arquivamento ou reassociação explícita.",
            )
        db.delete(rec)
        db.flush()
        collector.delete("category", cat_id)
        return collector

    if command == "category.reassignAndDelete":
        cat_id = _req_uuid(payload, "id")
        target_id = _req_uuid(payload, "reassignToCategoryId")
        if cat_id == target_id:
            raise CommandValidationError("VALIDATION_ERROR", "Selecione outra categoria para reassociação.")
        current = db.get(CategoryRecord, cat_id)
        target = db.get(CategoryRecord, target_id)
        if current is None or target is None:
            raise CommandValidationError("CATEGORY_NOT_FOUND", "Categoria não encontrada.")
        if target.type != current.type or target.archived:
            raise CommandValidationError(
                "INVALID_TARGET_CATEGORY",
                "A categoria de destino deve ser ativa e do mesmo tipo.",
            )

        for tx in db.scalars(select(TransactionRecord).where(TransactionRecord.category_id == cat_id)).all():
            tx.category_id = target_id
            tx.updated_at = now
            db.flush()
            collector.upsert("transaction", tx)

        for cp in db.scalars(select(CreditPurchaseRecord).where(CreditPurchaseRecord.category_id == cat_id)).all():
            cp.category_id = target_id
            cp.updated_at = now
            db.flush()
            collector.upsert("credit_purchase", cp)

        for rr in db.scalars(select(RecurringRuleRecord).where(RecurringRuleRecord.category_id == cat_id)).all():
            rr.category_id = target_id
            rr.updated_at = now
            db.flush()
            collector.upsert("recurring_rule", rr)

        target_months = {
            b.year_month for b in db.scalars(select(BudgetRecord).where(BudgetRecord.category_id == target_id)).all()
        }
        for b in db.scalars(select(BudgetRecord).where(BudgetRecord.category_id == cat_id)).all():
            if b.year_month in target_months:
                bid = b.id
                db.delete(b)
                db.flush()
                collector.delete("budget", bid)
            else:
                b.category_id = target_id
                b.updated_at = now
                db.flush()
                collector.upsert("budget", b)

        db.delete(current)
        db.flush()
        collector.delete("category", cat_id)
        return collector

    # ==================== DIRECT TRANSACTIONS ====================
    if command in ("directTransaction.create", "directTransaction.update"):
        tx_id = _req_uuid(payload, "id")
        tx_type = TransactionType(payload["type"])
        if tx_type not in (TransactionType.RECEIPT, TransactionType.DIRECT_EXPENSE):
            raise CommandValidationError("INVALID_TRANSACTION_TYPE", "Tipo de movimentação direta inválido.")
        desc = _req_str(payload, "description")
        amount = _req_cents(payload, "amountCents", positive=True)
        tx_date = _req_date(payload, "date")
        if tx_date > today:
            raise CommandValidationError(
                "FUTURE_DATE_NOT_ALLOWED",
                "Não é permitido registrar movimentação realizada em data futura. Use Recorrências ou Compromissos.",
            )
        acc_id = _req_uuid(payload, "accountId")
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        if acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Não é possível registrar em uma conta arquivada.")
        if tx_date < acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"Data anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
            )
        expected_cat_type = CategoryType.INCOME if tx_type == TransactionType.RECEIPT else CategoryType.EXPENSE
        resolved_cat_id, resolved_detail = _resolve_or_promote_category(
            db,
            category_id=_req_uuid(payload, "categoryId"),
            detail=_opt_str(payload, "detail", max_len=255),
            promote=bool(payload.get("promoteDetailToCategory", False)),
            promoted_category_id=_opt_uuid(payload, "promotedCategoryId"),
            expected_type=expected_cat_type,
            now=now,
            collector=collector,
        )
        direction = CashFlowDirection.IN.value if tx_type == TransactionType.RECEIPT else CashFlowDirection.OUT.value
        tx_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note")

        if command == "directTransaction.create":
            if db.get(TransactionRecord, tx_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Movimentação já existe.")
            rec = TransactionRecord(
                id=tx_id,
                type=tx_type.value,
                direction=direction,
                description=desc,
                amount_cents=amount,
                category_id=resolved_cat_id,
                detail=resolved_detail,
                date=tx_date,
                time=tx_time,
                note=note,
                account_id=acc_id,
                source_type=None,
                source_id=None,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("transaction", rec)
        else:
            rec = db.get(TransactionRecord, tx_id)
            if rec is None:
                raise CommandValidationError("TRANSACTION_NOT_FOUND", "Movimentação não encontrada.")
            if rec.source_type not in (None, "RECURRING"):
                raise CommandValidationError(
                    "MANAGED_BY_SOURCE",
                    f"Esta movimentação é controlada por outra entidade ({rec.source_type}). Edite pela origem.",
                )
            rec.type = tx_type.value
            rec.direction = direction
            rec.description = desc
            rec.amount_cents = amount
            rec.category_id = resolved_cat_id
            rec.detail = resolved_detail
            rec.date = tx_date
            rec.time = tx_time
            rec.note = note
            rec.account_id = acc_id
            rec.updated_at = now
            db.flush()
            collector.upsert("transaction", rec)
        return collector

    if command == "directTransaction.delete":
        tx_id = _req_uuid(payload, "id")
        rec = db.get(TransactionRecord, tx_id)
        if rec is None:
            raise CommandValidationError("TRANSACTION_NOT_FOUND", "Movimentação não encontrada.")
        if rec.type not in (
            TransactionType.RECEIPT.value,
            TransactionType.DIRECT_EXPENSE.value,
            TransactionType.BALANCE_ADJUSTMENT.value,
        ):
            raise CommandValidationError(
                "MANAGED_BY_SOURCE",
                "Exclua transferências, pagamentos de fatura ou empréstimos pela tela de origem.",
            )
        linked_occs = db.scalars(
            select(RecurringOccurrenceRecord).where(
                RecurringOccurrenceRecord.realized_source_type == "TRANSACTION",
                RecurringOccurrenceRecord.realized_source_id == tx_id,
            )
        ).all()
        for occ in linked_occs:
            occ.status = OccurrenceStatus.PLANNED.value
            occ.realized_source_type = None
            occ.realized_source_id = None
            occ.updated_at = now
            db.flush()
            collector.upsert("recurring_occurrence", occ)
        db.delete(rec)
        db.flush()
        collector.delete("transaction", tx_id)
        return collector

    # ==================== TRANSFERS ====================
    if command in ("transfer.create", "transfer.update"):
        tr_id = _req_uuid(payload, "id")
        from_id = _req_uuid(payload, "fromAccountId")
        to_id = _req_uuid(payload, "toAccountId")
        if from_id == to_id:
            raise CommandValidationError("SAME_ACCOUNT", "Conta de origem e destino devem ser diferentes.")
        amount = _req_cents(payload, "amountCents", positive=True)
        tr_date = _req_date(payload, "date")
        if tr_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da transferência não pode ser futura.")
        from_acc = db.get(AccountRecord, from_id)
        to_acc = db.get(AccountRecord, to_id)
        if from_acc is None or to_acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta de origem ou destino não encontrada.")
        if from_acc.archived or to_acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Contas arquivadas não aceitam transferências.")
        if tr_date < from_acc.opening_date or tr_date < to_acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                "A data da transferência não pode ser anterior ao saldo inicial das contas.",
            )
        tr_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note")
        reallocate = bool(payload.get("reallocateReservationsIfNeeded", False))
        explicit_reallocs: dict[str, tuple[str, str]] = {}
        for item in payload.get("reservationReallocations") or []:
            explicit_reallocs[item["goalId"]] = (item["outEventId"], item["inEventId"])

        if command == "transfer.create":
            out_tx_id = _req_uuid(payload, "outTransactionId")
            in_tx_id = _req_uuid(payload, "inTransactionId")
            if out_tx_id == in_tx_id:
                raise CommandValidationError("VALIDATION_ERROR", "outTransactionId e inTransactionId devem ser distintos.")
            if db.get(TransferRecord, tr_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Transferência já existe.")
            pre_snap = load_consistent_snapshot(db)
            collision = PlanningEngine.check_transfer_reservation_collision(pre_snap, from_id, amount, today)

            out_tx = TransactionRecord(
                id=out_tx_id,
                type=TransactionType.TRANSFER_OUT.value,
                direction=CashFlowDirection.OUT.value,
                description=f"Transferência para {to_acc.name}",
                amount_cents=amount,
                category_id=None,
                detail=None,
                date=tr_date,
                time=tr_time,
                note=note,
                account_id=from_id,
                source_type="TRANSFER",
                source_id=tr_id,
                created_at=now,
                updated_at=now,
            )
            in_tx = TransactionRecord(
                id=in_tx_id,
                type=TransactionType.TRANSFER_IN.value,
                direction=CashFlowDirection.IN.value,
                description=f"Transferência de {from_acc.name}",
                amount_cents=amount,
                category_id=None,
                detail=None,
                date=tr_date,
                time=tr_time,
                note=note,
                account_id=to_id,
                source_type="TRANSFER",
                source_id=tr_id,
                created_at=now,
                updated_at=now,
            )
            tr = TransferRecord(
                id=tr_id,
                from_account_id=from_id,
                to_account_id=to_id,
                amount_cents=amount,
                date=tr_date,
                time=tr_time,
                note=note,
                out_transaction_id=out_tx_id,
                in_transaction_id=in_tx_id,
                created_at=now,
                updated_at=now,
            )
            db.add(out_tx)
            db.add(in_tx)
            db.flush()
            db.add(tr)
            db.flush()
            collector.upsert("transaction", out_tx)
            collector.upsert("transaction", in_tx)
            collector.upsert("transfer", tr)

            if collision is not None and reallocate:
                to_move = collision.shortage_in_free_balance_cents
                for goal, reserved_in_from in collision.affected_goal_allocations:
                    if to_move <= 0:
                        break
                    move_amt = min(to_move, reserved_in_from)
                    out_ev_id, in_ev_id = explicit_reallocs.get(goal.id, (str(uuid.uuid4()), str(uuid.uuid4())))
                    ev_out = GoalReservationEventRecord(
                        id=out_ev_id,
                        goal_id=goal.id,
                        account_id=from_id,
                        signed_amount_cents=-move_amt,
                        date=tr_date,
                        note=f"Realocação por transferência para {to_acc.name}",
                        linked_transfer_id=tr_id,
                        created_at=now,
                    )
                    ev_in = GoalReservationEventRecord(
                        id=in_ev_id,
                        goal_id=goal.id,
                        account_id=to_id,
                        signed_amount_cents=move_amt,
                        date=tr_date,
                        note=f"Realocação por transferência de {from_acc.name}",
                        linked_transfer_id=tr_id,
                        created_at=now,
                    )
                    db.add_all([ev_out, ev_in])
                    db.flush()
                    collector.upsert("goal_reservation_event", ev_out)
                    collector.upsert("goal_reservation_event", ev_in)
                    to_move -= move_amt
        else:
            prev = db.get(TransferRecord, tr_id)
            if prev is None:
                raise CommandValidationError("TRANSFER_NOT_FOUND", "Transferência não encontrada.")
            out_tx = db.get(TransactionRecord, prev.out_transaction_id)
            in_tx = db.get(TransactionRecord, prev.in_transaction_id)
            if out_tx is None or in_tx is None:
                raise CommandValidationError("TRANSFER_CORRUPT", "Lançamentos vinculados ausentes.")
            for old_ev in db.scalars(
                select(GoalReservationEventRecord).where(GoalReservationEventRecord.linked_transfer_id == tr_id)
            ).all():
                old_id = old_ev.id
                db.delete(old_ev)
                collector.delete("goal_reservation_event", old_id)
            db.flush()

            out_tx.description = f"Transferência para {to_acc.name}"
            out_tx.amount_cents = amount
            out_tx.date = tr_date
            out_tx.time = tr_time
            out_tx.note = note
            out_tx.account_id = from_id
            out_tx.updated_at = now

            in_tx.description = f"Transferência de {from_acc.name}"
            in_tx.amount_cents = amount
            in_tx.date = tr_date
            in_tx.time = tr_time
            in_tx.note = note
            in_tx.account_id = to_id
            in_tx.updated_at = now

            prev.from_account_id = from_id
            prev.to_account_id = to_id
            prev.amount_cents = amount
            prev.date = tr_date
            prev.time = tr_time
            prev.note = note
            prev.updated_at = now
            db.flush()
            collector.upsert("transaction", out_tx)
            collector.upsert("transaction", in_tx)
            collector.upsert("transfer", prev)

            if reallocate:
                post_snap = load_consistent_snapshot(db)
                from_sum = next(
                    (
                        s
                        for s in AccountBalanceEngine.compute_consolidated(post_snap, today).account_summaries
                        if s.account.id == from_id
                    ),
                    None,
                )
                if from_sum is not None and from_sum.has_negative_free_balance_warning:
                    shortage = -from_sum.free_balance_cents
                    goals_by_id = {g.id: g for g in post_snap.goals}
                    by_goal: dict[str, int] = {}
                    for ev in post_snap.goal_reservation_events:
                        if ev.account_id == from_id and ev.date <= today:
                            by_goal[ev.goal_id] = by_goal.get(ev.goal_id, 0) + ev.signed_amount_cents
                    affected = sorted(
                        ((goals_by_id[gid], net) for gid, net in by_goal.items() if net > 0 and gid in goals_by_id),
                        key=lambda p: -p[1],
                    )
                    to_move = shortage
                    for goal, reserved_in_from in affected:
                        if to_move <= 0:
                            break
                        move_amt = min(to_move, reserved_in_from)
                        out_ev_id, in_ev_id = explicit_reallocs.get(goal.id, (str(uuid.uuid4()), str(uuid.uuid4())))
                        ev_out = GoalReservationEventRecord(
                            id=out_ev_id,
                            goal_id=goal.id,
                            account_id=from_id,
                            signed_amount_cents=-move_amt,
                            date=tr_date,
                            note=f"Realocação por transferência para {to_acc.name}",
                            linked_transfer_id=tr_id,
                            created_at=now,
                        )
                        ev_in = GoalReservationEventRecord(
                            id=in_ev_id,
                            goal_id=goal.id,
                            account_id=to_id,
                            signed_amount_cents=move_amt,
                            date=tr_date,
                            note=f"Realocação por transferência de {from_acc.name}",
                            linked_transfer_id=tr_id,
                            created_at=now,
                        )
                        db.add_all([ev_out, ev_in])
                        db.flush()
                        collector.upsert("goal_reservation_event", ev_out)
                        collector.upsert("goal_reservation_event", ev_in)
                        to_move -= move_amt
        return collector

    if command == "transfer.delete":
        tr_id = _req_uuid(payload, "id")
        tr = db.get(TransferRecord, tr_id)
        if tr is None:
            raise CommandValidationError("TRANSFER_NOT_FOUND", "Transferência não encontrada.")
        out_id = tr.out_transaction_id
        in_id = tr.in_transaction_id
        for ev in db.scalars(
            select(GoalReservationEventRecord).where(GoalReservationEventRecord.linked_transfer_id == tr_id)
        ).all():
            ev_id = ev.id
            db.delete(ev)
            collector.delete("goal_reservation_event", ev_id)
        db.flush()
        db.delete(tr)
        db.flush()
        collector.delete("transfer", tr_id)
        for tx_id in (out_id, in_id):
            tx = db.get(TransactionRecord, tx_id)
            if tx is not None:
                db.delete(tx)
                collector.delete("transaction", tx_id)
        db.flush()
        return collector

    # ==================== CREDIT CARDS ====================
    if command in ("creditCard.create", "creditCard.update"):
        card_id = _req_uuid(payload, "id")
        acc_id = _req_uuid(payload, "accountId")
        name = _req_str(payload, "name", max_len=120)
        closing_day = int(payload["closingDay"])
        due_day = int(payload["dueDay"])
        if not (1 <= closing_day <= 31 and 1 <= due_day <= 31):
            raise CommandValidationError("INVALID_CYCLE_DAYS", "Dias de fechamento e vencimento devem estar entre 1 e 31.")
        limit_cents = _opt_cents(payload, "limitCents", positive=True)
        color_hex = int(payload["colorHex"])
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta bancária vinculada não encontrada.")
        if acc.type != AccountType.BANK.value:
            raise CommandValidationError("INVALID_ACCOUNT_TYPE", "Cartão de crédito deve estar vinculado a uma conta bancária.")

        if command == "creditCard.create":
            if db.get(CreditCardRecord, card_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Cartão já existe.")
            rec = CreditCardRecord(
                id=card_id,
                account_id=acc_id,
                name=name,
                limit_cents=limit_cents,
                closing_day=closing_day,
                due_day=due_day,
                color_hex=color_hex,
                archived=False,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("credit_card", rec)
        else:
            rec = db.get(CreditCardRecord, card_id)
            if rec is None:
                raise CommandValidationError("CARD_NOT_FOUND", "Cartão não encontrado.")
            rec.account_id = acc_id
            rec.name = name
            rec.limit_cents = limit_cents
            rec.closing_day = closing_day
            rec.due_day = due_day
            rec.color_hex = color_hex
            rec.updated_at = now
            db.flush()
            collector.upsert("credit_card", rec)
            if bool(payload.get("updateFutureUnpaidInvoices", False)):
                invoices = db.scalars(
                    select(InvoiceRecord).where(
                        InvoiceRecord.card_id == card_id,
                        InvoiceRecord.closing_date > today,
                        InvoiceRecord.due_date > today,
                    )
                ).all()
                for inv in invoices:
                    has_pay = (
                        db.scalar(select(InvoicePaymentRecord.id).where(InvoicePaymentRecord.invoice_id == inv.id).limit(1))
                        is not None
                    )
                    has_hist = (
                        db.scalar(
                            select(CreditInstallmentRecord.id)
                            .where(
                                CreditInstallmentRecord.invoice_id == inv.id,
                                CreditInstallmentRecord.historical_paid_cents > 0,
                            )
                            .limit(1)
                        )
                        is not None
                    )
                    if not has_pay and not has_hist:
                        win = CreditCardEngine.compute_cycle_window(YearMonth.parse(inv.cycle), closing_day, due_day)
                        inv.closing_date = win.closing_date
                        inv.due_date = win.due_date
                        inv.updated_at = now
                        db.flush()
                        collector.upsert("invoice", inv)
        return collector

    if command == "creditCard.setArchived":
        card_id = _req_uuid(payload, "id")
        rec = db.get(CreditCardRecord, card_id)
        if rec is None:
            raise CommandValidationError("CARD_NOT_FOUND", "Cartão não encontrado.")
        rec.archived = bool(payload["archived"])
        rec.updated_at = now
        db.flush()
        collector.upsert("credit_card", rec)
        return collector

    # ==================== CREDIT PURCHASES, INVOICES, PAYMENTS, ADJUSTMENTS ====================
    if command in ("creditPurchase.create", "creditPurchase.update"):
        purchase_id = _req_uuid(payload, "id")
        card_id = _req_uuid(payload, "cardId")
        desc = _req_str(payload, "description")
        total_cents = _req_cents(payload, "totalCents", positive=True)
        p_date = _req_date(payload, "date")
        if p_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da compra não pode ser futura.")
        inst_count = _req_strict_int(payload, "installmentCount")
        if not (1 <= inst_count <= 120):
            raise CommandValidationError("INVALID_INSTALLMENT_COUNT", "Quantidade de parcelas deve ser entre 1 e 120.")
        hist_paid = _opt_strict_int(payload, "historicalPaidCount", default=0)
        if not (0 <= hist_paid <= inst_count):
            raise CommandValidationError("INVALID_HISTORICAL_PAID", "Parcelas já pagas inválidas.")
        first_cycle = _req_ym(payload, "firstCycle")
        card = db.get(CreditCardRecord, card_id)
        if card is None:
            raise CommandValidationError("CARD_NOT_FOUND", "Cartão não encontrado.")
        if card.archived and command == "creditPurchase.create":
            raise CommandValidationError("CARD_ARCHIVED", "Não é possível registrar compras em cartão arquivado.")

        resolved_cat_id, resolved_detail = _resolve_or_promote_category(
            db,
            category_id=_req_uuid(payload, "categoryId"),
            detail=_opt_str(payload, "detail", max_len=255),
            promote=_opt_strict_bool(payload, "promoteDetailToCategory", default=False),
            promoted_category_id=_opt_uuid(payload, "promotedCategoryId"),
            expected_type=CategoryType.EXPENSE,
            now=now,
            collector=collector,
        )
        p_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note")
        inst_ids = _opt_uuid_list(payload, "installmentIds")
        inv_cands = _opt_invoice_candidates(payload, "invoiceCandidates")
        confirm_hist = _opt_strict_bool(payload, "confirmHistoricalPaidAdjustment", default=False)
        confirm_closed = _opt_strict_bool(payload, "confirmClosedInvoiceAdjustment", default=False)
        custom_amounts = _parse_opt_installment_amounts(
            payload,
            total_cents=total_cents,
            installment_count=inst_count,
        )

        if command == "creditPurchase.create":
            if db.get(CreditPurchaseRecord, purchase_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Compra já existe.")
            rec = CreditPurchaseRecord(
                id=purchase_id,
                card_id=card_id,
                category_id=resolved_cat_id,
                description=desc,
                detail=resolved_detail,
                total_cents=total_cents,
                date=p_date,
                time=p_time,
                installment_count=inst_count,
                first_cycle=str(first_cycle),
                historical_paid_count=hist_paid,
                note=note,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("credit_purchase", rec)
            _create_installments_and_invoices(
                db,
                purchase_id=purchase_id,
                card=card,
                total_cents=total_cents,
                installment_count=inst_count,
                first_cycle=first_cycle,
                historical_paid_count=hist_paid,
                installment_ids=inst_ids,
                invoice_candidates=inv_cands,
                now=now,
                collector=collector,
                installment_amounts_cents=custom_amounts,
            )
        else:
            prev = db.get(CreditPurchaseRecord, purchase_id)
            if prev is None:
                raise CommandValidationError("PURCHASE_NOT_FOUND", "Compra não encontrada.")
            prev_insts = db.scalars(
                select(CreditInstallmentRecord)
                .where(CreditInstallmentRecord.purchase_id == purchase_id)
                .order_by(CreditInstallmentRecord.sequence.asc())
            ).all()
            prev_inst_ids = [i.id for i in prev_insts]
            prev_amounts = [i.amount_cents for i in prev_insts]
            prev_is_custom = bool(prev_insts) and (
                len(prev_insts) != prev.installment_count
                or is_custom_installment_distribution(prev.total_cents, prev_amounts)
            )
            structural = (
                prev.card_id != card_id
                or prev.installment_count != inst_count
                or prev.first_cycle != str(first_cycle)
                or prev.historical_paid_count != hist_paid
                or len(prev_insts) != inst_count
            )
            total_changed = prev.total_cents != total_cents

            if custom_amounts is not None:
                target_amounts: list[int] | None = custom_amounts
            elif prev_is_custom and (structural or total_changed):
                raise CommandSemanticConflictError(
                    "CUSTOM_INSTALLMENTS_REQUIRED",
                    "Esta compra possui valores de parcelas personalizados. Envie installmentAmountsCents explicitamente para alterar total ou estrutura.",
                    entity_refs=[("credit_purchase", prev.id)] + [("credit_installment", i.id) for i in prev_insts],
                    details={"purchaseId": prev.id, "hasCustomInstallments": True},
                )
            elif structural or total_changed:
                target_amounts = split_installments(total_cents, inst_count)
            else:
                target_amounts = None

            alloc_by_inst_id: dict[str, int] = {}
            if prev_inst_ids:
                for alloc in db.scalars(
                    select(InvoiceAllocationRecord).where(InvoiceAllocationRecord.installment_id.in_(prev_inst_ids))
                ).all():
                    alloc_by_inst_id[alloc.installment_id] = (
                        alloc_by_inst_id.get(alloc.installment_id, 0) + alloc.amount_cents
                    )
            has_any_payments = any(v > 0 for v in alloc_by_inst_id.values())

            invoice_ids = {i.invoice_id for i in prev_insts}
            invoices_by_id: dict[str, InvoiceRecord] = (
                {
                    inv.id: inv
                    for inv in db.scalars(select(InvoiceRecord).where(InvoiceRecord.id.in_(invoice_ids))).all()
                }
                if invoice_ids
                else {}
            )
            paid_invoice_ids: set[str] = (
                set(
                    db.scalars(
                        select(InvoicePaymentRecord.invoice_id).where(
                            InvoicePaymentRecord.invoice_id.in_(invoice_ids)
                        )
                    ).all()
                )
                if invoice_ids
                else set()
            )
            adj_by_invoice_id: dict[str, int] = {}
            for adj in db.scalars(
                select(CreditAdjustmentRecord).where(CreditAdjustmentRecord.purchase_id == purchase_id)
            ).all():
                adj_by_invoice_id[adj.invoice_id] = adj_by_invoice_id.get(adj.invoice_id, 0) + adj.amount_cents

            active_cc_ants = db.scalars(
                select(CreditInstallmentAnticipationRecord).where(
                    CreditInstallmentAnticipationRecord.purchase_id == purchase_id,
                    CreditInstallmentAnticipationRecord.status == AnticipationStatus.ACTIVE.value,
                )
            ).all()
            active_cc_ant_ids = [a.id for a in active_cc_ants]
            anticipated_inst_ids: set[str] = (
                set(
                    db.scalars(
                        select(CreditInstallmentAnticipationItemRecord.installment_id).where(
                            CreditInstallmentAnticipationItemRecord.anticipation_id.in_(active_cc_ant_ids)
                        )
                    ).all()
                )
                if active_cc_ant_ids
                else set()
            )

            if structural:
                if active_cc_ants:
                    raise CommandSemanticConflictError(
                        "PURCHASE_HAS_ACTIVE_ANTICIPATION",
                        "Esta compra possui antecipação de parcelas ativa. Reverta a antecipação antes de alterar a estrutura da compra.",
                        entity_refs=[("credit_purchase", purchase_id)]
                        + [("credit_installment_anticipation", a.id) for a in active_cc_ants],
                    )
                if has_any_payments or bool(paid_invoice_ids):
                    raise CommandValidationError(
                        "PURCHASE_HAS_PAYMENTS",
                        "Esta compra possui pagamentos de fatura vinculados. Estorne ou ajuste os pagamentos antes de alterar valores ou parcelas.",
                    )
                historical_affected = [i for i in prev_insts if i.historical_paid_cents > 0]
                if historical_affected and not confirm_hist:
                    raise CommandValidationError(
                        "CONFIRMATION_REQUIRED_HISTORICAL_PAID",
                        "Alterar estruturalmente compra com parcelas historicamente pagas exige confirmação explícita.",
                        details={
                            "affectedSequences": [i.sequence for i in historical_affected],
                            "confirmationField": "confirmHistoricalPaidAdjustment",
                        },
                    )
                closed_unpaid_affected = [
                    i
                    for i in prev_insts
                    if i.historical_paid_cents == 0
                    and i.invoice_id in invoices_by_id
                    and invoices_by_id[i.invoice_id].closing_date <= today
                ]
                if closed_unpaid_affected and not confirm_closed:
                    raise CommandValidationError(
                        "CONFIRMATION_REQUIRED_CLOSED_INVOICE",
                        "Alterar estruturalmente parcelas em faturas já fechadas exige confirmação explícita.",
                        details={
                            "affectedSequences": [i.sequence for i in closed_unpaid_affected],
                            "affectedCycles": [invoices_by_id[i.invoice_id].cycle for i in closed_unpaid_affected],
                            "confirmationField": "confirmClosedInvoiceAdjustment",
                        },
                    )
                if adj_by_invoice_id:
                    assert target_amounts is not None
                    new_cycles_amounts = {
                        str(first_cycle.plus_months(idx)): amt for idx, amt in enumerate(target_amounts)
                    }
                    for adj_inv_id, adj_cents in adj_by_invoice_id.items():
                        inv_rec = invoices_by_id.get(adj_inv_id)
                        if (
                            prev.card_id != card_id
                            or inv_rec is None
                            or inv_rec.cycle not in new_cycles_amounts
                            or new_cycles_amounts[inv_rec.cycle] < adj_cents
                        ):
                            raise CommandValidationError(
                                "PURCHASE_HAS_ADJUSTMENTS",
                                "Esta compra possui estornos vinculados em faturas incompatíveis com a alteração estrutural.",
                                details={"invoiceId": adj_inv_id, "adjustmentsCents": str(adj_cents)},
                            )
                prev.card_id = card_id
                prev.category_id = resolved_cat_id
                prev.description = desc
                prev.detail = resolved_detail
                prev.total_cents = total_cents
                prev.date = p_date
                prev.time = p_time
                prev.installment_count = inst_count
                prev.first_cycle = str(first_cycle)
                prev.historical_paid_count = hist_paid
                prev.note = note
                prev.updated_at = now
                db.flush()
                collector.upsert("credit_purchase", prev)
                for pi in prev_insts:
                    pid = pi.id
                    db.delete(pi)
                    collector.delete("credit_installment", pid)
                db.flush()
                _create_installments_and_invoices(
                    db,
                    purchase_id=purchase_id,
                    card=card,
                    total_cents=total_cents,
                    installment_count=inst_count,
                    first_cycle=first_cycle,
                    historical_paid_count=hist_paid,
                    installment_ids=inst_ids,
                    invoice_candidates=inv_cands,
                    now=now,
                    collector=collector,
                    installment_amounts_cents=target_amounts,
                )
            else:
                changed_pairs = (
                    [(inst, new_amt) for inst, new_amt in zip(prev_insts, target_amounts) if new_amt != inst.amount_cents]
                    if target_amounts is not None
                    else []
                )
                for inst, new_amt in changed_pairs:
                    if inst.id in anticipated_inst_ids:
                        raise CommandSemanticConflictError(
                            "INSTALLMENT_ANTICIPATED_LOCKED",
                            f"A parcela {inst.sequence}/{prev.installment_count} está vinculada a uma antecipação ativa. Reverta a antecipação antes de alterar seu valor.",
                            entity_refs=[("credit_purchase", purchase_id), ("credit_installment", inst.id)],
                        )
                    alloc_paid = alloc_by_inst_id.get(inst.id, 0)
                    if alloc_paid > 0:
                        raise CommandValidationError(
                            "PURCHASE_HAS_PAYMENTS",
                            f"A parcela {inst.sequence}/{prev.installment_count} possui pagamento de fatura vinculado e não pode ser alterada.",
                            details={
                                "installmentId": inst.id,
                                "sequence": inst.sequence,
                                "allocatedPaidCents": str(alloc_paid),
                            },
                        )
                    if inst.invoice_id in paid_invoice_ids:
                        raise CommandValidationError(
                            "PURCHASE_HAS_PAYMENTS",
                            f"A fatura da parcela {inst.sequence}/{prev.installment_count} já possui pagamento registrado; estorne o pagamento antes de alterar valores nesta fatura.",
                            details={
                                "installmentId": inst.id,
                                "sequence": inst.sequence,
                                "invoiceId": inst.invoice_id,
                            },
                        )
                    adj_cents = adj_by_invoice_id.get(inst.invoice_id, 0)
                    if adj_cents > new_amt:
                        raise CommandValidationError(
                            "INSTALLMENT_BELOW_ADJUSTMENTS",
                            f"A parcela {inst.sequence}/{prev.installment_count} não pode ser menor que os estornos já registrados ({format_brl(adj_cents)}).",
                            details={
                                "installmentId": inst.id,
                                "sequence": inst.sequence,
                                "adjustmentsCents": str(adj_cents),
                            },
                        )

                historical_changed = [inst for inst, _ in changed_pairs if inst.historical_paid_cents > 0]
                if historical_changed and not confirm_hist:
                    raise CommandValidationError(
                        "CONFIRMATION_REQUIRED_HISTORICAL_PAID",
                        "Alterar parcelas historicamente pagas exige confirmação explícita.",
                        details={
                            "affectedSequences": [i.sequence for i in historical_changed],
                            "confirmationField": "confirmHistoricalPaidAdjustment",
                        },
                    )

                closed_unpaid_changed = [
                    inst
                    for inst, _ in changed_pairs
                    if inst.historical_paid_cents == 0
                    and inst.invoice_id in invoices_by_id
                    and invoices_by_id[inst.invoice_id].closing_date <= today
                ]
                if closed_unpaid_changed and not confirm_closed:
                    raise CommandValidationError(
                        "CONFIRMATION_REQUIRED_CLOSED_INVOICE",
                        "Alterar parcelas em faturas já fechadas exige confirmação explícita.",
                        details={
                            "affectedSequences": [i.sequence for i in closed_unpaid_changed],
                            "affectedCycles": [invoices_by_id[i.invoice_id].cycle for i in closed_unpaid_changed],
                            "confirmationField": "confirmClosedInvoiceAdjustment",
                        },
                    )

                prev.card_id = card_id
                prev.category_id = resolved_cat_id
                prev.description = desc
                prev.detail = resolved_detail
                prev.total_cents = total_cents
                prev.date = p_date
                prev.time = p_time
                prev.installment_count = inst_count
                prev.first_cycle = str(first_cycle)
                prev.historical_paid_count = hist_paid
                prev.note = note
                prev.updated_at = now
                db.flush()
                collector.upsert("credit_purchase", prev)

                for inst, new_amt in changed_pairs:
                    old_amt = inst.amount_cents
                    inst.amount_cents = new_amt
                    if inst.historical_paid_cents > 0:
                        if inst.historical_paid_cents == old_amt or inst.historical_paid_cents > new_amt:
                            inst.historical_paid_cents = new_amt
                    inst.updated_at = now
                    db.flush()
                    collector.upsert("credit_installment", inst)

                if prev_insts and sum(i.amount_cents for i in prev_insts) != prev.total_cents:
                    raise CommandValidationError(
                        "INSTALLMENT_SUM_MISMATCH",
                        "Invariante violada: a soma das parcelas persistidas difere do total da compra.",
                    )
        return collector

    if command == "creditPurchase.delete":
        purchase_id = _req_uuid(payload, "id")
        purchase = db.get(CreditPurchaseRecord, purchase_id)
        if purchase is None:
            raise CommandValidationError("PURCHASE_NOT_FOUND", "Compra não encontrada.")
        insts = db.scalars(
            select(CreditInstallmentRecord).where(CreditInstallmentRecord.purchase_id == purchase_id)
        ).all()
        inst_ids = [i.id for i in insts]
        if inst_ids and db.scalar(
            select(InvoiceAllocationRecord.id).where(InvoiceAllocationRecord.installment_id.in_(inst_ids)).limit(1)
        ) is not None:
            raise CommandValidationError(
                "PURCHASE_HAS_PAYMENTS",
                "Não é possível excluir compra com pagamentos de fatura registrados. Estorne os pagamentos primeiro.",
            )
        ants = db.scalars(
            select(CreditInstallmentAnticipationRecord).where(
                CreditInstallmentAnticipationRecord.purchase_id == purchase_id
            )
        ).all()
        if any(a.status == AnticipationStatus.ACTIVE.value for a in ants):
            raise CommandSemanticConflictError(
                "PURCHASE_HAS_ACTIVE_ANTICIPATION",
                "Não é possível excluir compra com antecipação de parcelas ativa. Reverta a antecipação primeiro.",
                entity_refs=[("credit_purchase", purchase_id)],
            )
        for occ in db.scalars(
            select(RecurringOccurrenceRecord).where(
                RecurringOccurrenceRecord.realized_source_type == "CREDIT_PURCHASE",
                RecurringOccurrenceRecord.realized_source_id == purchase_id,
            )
        ).all():
            occ.status = OccurrenceStatus.PLANNED.value
            occ.realized_source_type = None
            occ.realized_source_id = None
            occ.updated_at = now
            db.flush()
            collector.upsert("recurring_occurrence", occ)
        for adj in db.scalars(
            select(CreditAdjustmentRecord).where(CreditAdjustmentRecord.purchase_id == purchase_id)
        ).all():
            aid = adj.id
            db.delete(adj)
            collector.delete("credit_adjustment", aid)
        db.flush()
        for ant in ants:
            for ait in db.scalars(
                select(CreditInstallmentAnticipationItemRecord).where(
                    CreditInstallmentAnticipationItemRecord.anticipation_id == ant.id
                )
            ).all():
                ait_id = ait.id
                db.delete(ait)
                collector.delete("credit_installment_anticipation_item", ait_id)
            db.flush()
            ant_id = ant.id
            db.delete(ant)
            collector.delete("credit_installment_anticipation", ant_id)
        db.flush()
        for inst in insts:
            iid = inst.id
            db.delete(inst)
            collector.delete("credit_installment", iid)
        db.flush()
        db.delete(purchase)
        db.flush()
        collector.delete("credit_purchase", purchase_id)
        return collector

    if command == "creditPurchase.anticipateInstallments":
        ant_id = _req_uuid(payload, "id")
        purchase_id = _req_uuid(payload, "purchaseId")
        raw_inst_ids = _opt_uuid_list(payload, "installmentIds")
        if not raw_inst_ids:
            raise CommandValidationError(
                "EMPTY_INSTALLMENT_SELECTION",
                "Selecione ao menos uma parcela futura elegível para antecipar.",
            )
        if len(raw_inst_ids) != len(set(raw_inst_ids)):
            raise CommandValidationError(
                "DUPLICATE_INSTALLMENT_SELECTION",
                "A seleção contém parcelas duplicadas.",
            )
        target_cycle = _req_ym(payload, "targetCycle")
        target_inv_cand_id = _opt_uuid(payload, "targetInvoiceCandidateId")
        raw_disc = payload.get("discountCents", "0")
        discount_cents = _req_cents({"discountCents": "0" if raw_disc is None else raw_disc}, "discountCents")
        if discount_cents < 0:
            raise CommandValidationError(
                "INVALID_DISCOUNT",
                "O desconto de antecipação não pode ser negativo.",
            )
        ant_date = _req_date(payload, "date")
        if ant_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da antecipação não pode ser futura.")
        note = _opt_str(payload, "note", max_len=500)
        confirm_closed = _opt_strict_bool(payload, "confirmClosedInvoiceAdjustment", default=False)

        raw_items_meta = payload.get("items")
        item_id_map: dict[str, tuple[str, str | None]] = {}
        if raw_items_meta is not None:
            if not isinstance(raw_items_meta, list):
                raise CommandValidationError("VALIDATION_ERROR", "Campo 'items' deve ser uma lista.")
            for raw_it in raw_items_meta:
                if not isinstance(raw_it, dict):
                    raise CommandValidationError("VALIDATION_ERROR", "Cada item de 'items' deve ser um objeto.")
                i_inst_id = _req_uuid(raw_it, "installmentId")
                i_row_id = _opt_uuid(raw_it, "id") or str(uuid.uuid4())
                i_adj_id = _opt_uuid(raw_it, "adjustmentId")
                item_id_map[i_inst_id] = (i_row_id, i_adj_id)

        if db.get(CreditInstallmentAnticipationRecord, ant_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Antecipação já existe.")
        purchase = db.get(CreditPurchaseRecord, purchase_id)
        if purchase is None:
            raise CommandValidationError("PURCHASE_NOT_FOUND", "Compra no cartão não encontrada.")
        card = db.get(CreditCardRecord, purchase.card_id)
        if card is None:
            raise CommandValidationError("CARD_NOT_FOUND", "Cartão da compra não encontrado.")
        if card.archived:
            raise CommandValidationError(
                "CARD_ARCHIVED",
                "Cartão arquivado. Desarquive o cartão antes de antecipar parcelas.",
            )

        snap = load_consistent_snapshot(db)
        inv_summaries = {s.invoice.id: s for s in CreditCardEngine.build_invoice_summaries(snap, today)}
        purchase_summary = next(
            (ps for ps in CreditCardEngine.build_purchase_summaries(snap, today) if ps.purchase.id == purchase_id),
            None,
        )
        if purchase_summary is None:
            raise CommandValidationError("PURCHASE_NOT_FOUND", "Resumo da compra não encontrado.")

        inst_status_by_id = {it.installment.id: it for it in purchase_summary.installments}

        active_ant_inst_ids = {
            row.installment_id
            for row in db.scalars(
                select(CreditInstallmentAnticipationItemRecord)
                .join(
                    CreditInstallmentAnticipationRecord,
                    CreditInstallmentAnticipationItemRecord.anticipation_id == CreditInstallmentAnticipationRecord.id,
                )
                .where(
                    CreditInstallmentAnticipationRecord.purchase_id == purchase_id,
                    CreditInstallmentAnticipationRecord.status == AnticipationStatus.ACTIVE.value,
                )
            ).all()
        }

        for iid in raw_inst_ids:
            inst_status = inst_status_by_id.get(iid)
            if inst_status is None:
                existing_other = db.get(CreditInstallmentRecord, iid)
                if existing_other is not None:
                    raise CommandValidationError(
                        "INSTALLMENT_PURCHASE_MISMATCH",
                        "Uma das parcelas selecionadas não pertence à compra informada.",
                        details={"installmentId": iid},
                    )
                raise CommandValidationError(
                    "INSTALLMENT_NOT_FOUND",
                    "Parcela selecionada não encontrada.",
                    details={"installmentId": iid},
                )
            if iid in active_ant_inst_ids:
                raise CommandSemanticConflictError(
                    "INSTALLMENT_ALREADY_ANTICIPATED",
                    f"A parcela {inst_status.installment.sequence}/{purchase.installment_count} já foi antecipada em uma operação ativa.",
                    entity_refs=[("credit_purchase", purchase_id), ("credit_installment", iid)],
                )
            if inst_status.is_paid:
                raise CommandValidationError(
                    "INSTALLMENT_ALREADY_PAID",
                    f"A parcela {inst_status.installment.sequence}/{purchase.installment_count} já está quitada e não pode ser antecipada.",
                    details={"installmentId": iid, "sequence": inst_status.installment.sequence},
                )
            if inst_status.historical_paid_cents > 0 or inst_status.allocated_paid_cents > 0:
                raise CommandValidationError(
                    "INSTALLMENT_PARTIALLY_PAID",
                    f"A parcela {inst_status.installment.sequence}/{purchase.installment_count} está parcialmente paga e não pode ser antecipada.",
                    details={"installmentId": iid, "sequence": inst_status.installment.sequence},
                )
            if inst_status.adjusted_cents > 0:
                raise CommandValidationError(
                    "INSTALLMENT_HAS_ADJUSTMENTS",
                    f"A parcela {inst_status.installment.sequence}/{purchase.installment_count} já possui estorno ou ajuste vinculado.",
                    details={"installmentId": iid, "sequence": inst_status.installment.sequence},
                )
            src_inv_sum = inv_summaries.get(inst_status.invoice.id)
            if src_inv_sum is not None and src_inv_sum.cash_paid_cents > 0:
                raise CommandValidationError(
                    "SOURCE_INVOICE_HAS_PAYMENTS",
                    f"A fatura de origem ({inst_status.invoice.cycle}) da parcela {inst_status.installment.sequence} já possui pagamento registrado.",
                    details={"installmentId": iid, "invoiceId": inst_status.invoice.id},
                )
            if target_cycle >= inst_status.invoice.cycle:
                raise CommandValidationError(
                    "INVALID_TARGET_CYCLE",
                    f"A fatura de destino ({target_cycle}) deve ser anterior à fatura de origem ({inst_status.invoice.cycle}) da parcela {inst_status.installment.sequence}.",
                    details={
                        "installmentId": iid,
                        "originCycle": str(inst_status.invoice.cycle),
                        "targetCycle": str(target_cycle),
                    },
                )

        target_window = CreditCardEngine.compute_cycle_window(target_cycle, card.closing_day, card.due_day)
        existing_target_inv = db.scalar(
            select(InvoiceRecord).where(InvoiceRecord.card_id == card.id, InvoiceRecord.cycle == str(target_cycle))
        )
        if existing_target_inv is not None:
            if existing_target_inv.card_id != purchase.card_id:
                raise CommandValidationError("INVOICE_CARD_MISMATCH", "Fatura de destino pertence a outro cartão.")
            effective_closing_date = existing_target_inv.closing_date
            target_inv_sum = inv_summaries.get(existing_target_inv.id)
            if target_inv_sum is not None:
                if target_inv_sum.status == InvoiceStatus.PAID:
                    raise CommandValidationError(
                        "TARGET_INVOICE_ALREADY_PAID",
                        f"A fatura de destino ({target_cycle}) já está integralmente quitada.",
                        details={"targetInvoiceId": existing_target_inv.id, "targetCycle": str(target_cycle)},
                    )
                if target_inv_sum.cash_paid_cents > 0:
                    raise CommandValidationError(
                        "TARGET_INVOICE_HAS_PAYMENTS",
                        f"A fatura de destino ({target_cycle}) já possui pagamentos registrados. Escolha uma fatura sem pagamentos ou estorne o pagamento primeiro.",
                        details={"targetInvoiceId": existing_target_inv.id, "targetCycle": str(target_cycle)},
                    )
        else:
            effective_closing_date = target_window.closing_date

        if effective_closing_date < purchase.date:
            raise CommandValidationError(
                "TARGET_INVOICE_BEFORE_PURCHASE",
                f"A fatura de destino ({target_cycle}) fechou antes da data da compra ({format_date_br(purchase.date)}).",
                details={"targetCycle": str(target_cycle), "purchaseDate": purchase.date.isoformat()},
            )

        target_is_closed = effective_closing_date <= today

        if target_is_closed and not confirm_closed:
            raise CommandValidationError(
                "CONFIRMATION_REQUIRED_CLOSED_INVOICE",
                f"A fatura de destino ({target_cycle}) já está fechada. Confirme explicitamente para antecipar para esta fatura.",
                details={
                    "targetCycle": str(target_cycle),
                    "confirmationField": "confirmClosedInvoiceAdjustment",
                },
            )

        nominal_total = sum(inst_status_by_id[iid].installment.amount_cents for iid in raw_inst_ids)
        if discount_cents > nominal_total:
            raise CommandValidationError(
                "INVALID_DISCOUNT",
                f"O desconto ({format_brl(discount_cents)}) não pode exceder o valor nominal antecipado ({format_brl(nominal_total)}).",
                details={"nominalTotalCents": str(nominal_total), "discountCents": str(discount_cents)},
            )

        plan = CreditCardEngine.plan_installment_anticipation(
            purchase_summary=purchase_summary,
            installment_ids=raw_inst_ids,
            target_cycle=target_cycle,
            discount_cents=discount_cents,
        )

        # Create or reuse target invoice
        if existing_target_inv is not None:
            target_inv = existing_target_inv
        else:
            cand_id = target_inv_cand_id or str(uuid.uuid4())
            if db.get(InvoiceRecord, cand_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"ID de fatura já existe: {cand_id}")
            target_inv = InvoiceRecord(
                id=cand_id,
                card_id=card.id,
                cycle=str(target_cycle),
                closing_date=target_window.closing_date,
                due_date=target_window.due_date,
                created_at=now,
                updated_at=now,
            )
            db.add(target_inv)
            db.flush()
            collector.upsert("invoice", target_inv)

        ant_rec = CreditInstallmentAnticipationRecord(
            id=ant_id,
            purchase_id=purchase.id,
            card_id=card.id,
            target_invoice_id=target_inv.id,
            target_cycle=str(target_cycle),
            date=ant_date,
            nominal_total_cents=plan.nominal_total_cents,
            discount_cents=plan.discount_cents,
            net_total_cents=plan.net_total_cents,
            note=note,
            status=AnticipationStatus.ACTIVE.value,
            reversed_at=None,
            reversal_reason=None,
            created_at=now,
            updated_at=now,
        )
        db.add(ant_rec)
        db.flush()
        collector.upsert("credit_installment_anticipation", ant_rec)

        discount_reason = note or f"Desconto de antecipação de parcelas ({target_cycle})"
        for plan_item in plan.items:
            inst_rec = db.get(CreditInstallmentRecord, plan_item.installment_id)
            assert inst_rec is not None
            inst_rec.invoice_id = target_inv.id
            inst_rec.updated_at = now
            db.flush()
            collector.upsert("credit_installment", inst_rec)

            row_id, cand_adj_id = item_id_map.get(plan_item.installment_id, (str(uuid.uuid4()), None))
            if db.get(CreditInstallmentAnticipationItemRecord, row_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"ID de item de antecipação já existe: {row_id}")
            item_rec = CreditInstallmentAnticipationItemRecord(
                id=row_id,
                anticipation_id=ant_rec.id,
                installment_id=plan_item.installment_id,
                sequence=plan_item.sequence,
                from_invoice_id=plan_item.from_invoice_id,
                from_cycle=str(plan_item.from_cycle),
                to_invoice_id=target_inv.id,
                to_cycle=str(target_cycle),
                nominal_amount_cents=plan_item.nominal_amount_cents,
                discount_allocated_cents=plan_item.discount_allocated_cents,
                net_amount_cents=plan_item.net_amount_cents,
                created_at=now,
            )
            db.add(item_rec)
            db.flush()
            collector.upsert("credit_installment_anticipation_item", item_rec)

            if plan_item.discount_allocated_cents > 0:
                adj_id = cand_adj_id or str(uuid.uuid4())
                if db.get(CreditAdjustmentRecord, adj_id) is not None:
                    raise CommandValidationError("DUPLICATE_ID", f"ID de ajuste já existe: {adj_id}")
                adj_rec = CreditAdjustmentRecord(
                    id=adj_id,
                    purchase_id=purchase.id,
                    invoice_id=target_inv.id,
                    installment_id=plan_item.installment_id,
                    anticipation_id=ant_rec.id,
                    kind=CreditAdjustmentKind.ANTICIPATION_DISCOUNT.value,
                    amount_cents=plan_item.discount_allocated_cents,
                    date=ant_date,
                    reason=discount_reason,
                    created_at=now,
                    updated_at=now,
                )
                db.add(adj_rec)
                db.flush()
                collector.upsert("credit_adjustment", adj_rec)

        return collector

    if command == "creditPurchase.reverseAnticipation":
        ant_id = _req_uuid(payload, "anticipationId")
        purchase_id_opt = _opt_uuid(payload, "purchaseId")
        reason = _opt_str(payload, "reason", max_len=500)
        confirm_closed = _opt_strict_bool(payload, "confirmClosedInvoiceAdjustment", default=False)

        ant = db.get(CreditInstallmentAnticipationRecord, ant_id)
        if ant is None:
            raise CommandValidationError("ANTICIPATION_NOT_FOUND", "Antecipação não encontrada.")
        if purchase_id_opt is not None and ant.purchase_id != purchase_id_opt:
            raise CommandValidationError(
                "ANTICIPATION_PURCHASE_MISMATCH",
                "A antecipação informada não pertence a esta compra.",
            )

        block = evaluate_credit_anticipation_reversal_block(db, ant, today)
        if block is not None:
            code, msg = block
            raise CommandSemanticConflictError(
                code,
                msg,
                entity_refs=[("credit_installment_anticipation", ant.id), ("credit_purchase", ant.purchase_id)],
            )

        items = db.scalars(
            select(CreditInstallmentAnticipationItemRecord)
            .where(CreditInstallmentAnticipationItemRecord.anticipation_id == ant.id)
            .order_by(CreditInstallmentAnticipationItemRecord.sequence.asc())
        ).all()

        affected_invoice_ids = {ant.target_invoice_id} | {it.from_invoice_id for it in items}
        closed_cycles: list[str] = []
        for inv_id in affected_invoice_ids:
            inv_rec = db.get(InvoiceRecord, inv_id)
            if inv_rec is not None and inv_rec.closing_date <= today:
                closed_cycles.append(inv_rec.cycle)
        if closed_cycles and not confirm_closed:
            raise CommandValidationError(
                "CONFIRMATION_REQUIRED_CLOSED_INVOICE",
                "Desfazer antecipação envolvendo faturas já fechadas exige confirmação explícita.",
                details={
                    "affectedCycles": sorted(set(closed_cycles)),
                    "confirmationField": "confirmClosedInvoiceAdjustment",
                },
            )

        # Delete ONLY discount adjustments created by this anticipation
        ant_adjs = db.scalars(
            select(CreditAdjustmentRecord).where(CreditAdjustmentRecord.anticipation_id == ant.id)
        ).all()
        for adj in ant_adjs:
            aid = adj.id
            db.delete(adj)
            collector.delete("credit_adjustment", aid)
        db.flush()

        # Restore each installment to its original invoice
        for it in items:
            inst = db.get(CreditInstallmentRecord, it.installment_id)
            assert inst is not None
            inst.invoice_id = it.from_invoice_id
            inst.updated_at = now
            db.flush()
            collector.upsert("credit_installment", inst)

        # Non-destructive history update
        ant.status = AnticipationStatus.REVERSED.value
        ant.reversed_at = now
        ant.reversal_reason = reason
        ant.updated_at = now
        db.flush()
        collector.upsert("credit_installment_anticipation", ant)
        return collector

    if command == "invoice.pay":
        payment_id = _req_uuid(payload, "paymentId")
        cash_tx_id = _req_uuid(payload, "cashTransactionId")
        invoice_id = _req_uuid(payload, "invoiceId")
        acc_id = _req_uuid(payload, "accountId")
        amount = _req_cents(payload, "amountCents", positive=True)
        pay_date = _req_date(payload, "date")
        if pay_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data do pagamento não pode ser futura.")
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta pagadora não encontrada.")
        if acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Selecione uma conta pagadora ativa.")
        if pay_date < acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"Data do pagamento anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
            )
        snap = load_consistent_snapshot(db)
        inv_summary = next(
            (s for s in CreditCardEngine.build_invoice_summaries(snap, today) if s.invoice.id == invoice_id),
            None,
        )
        if inv_summary is None:
            raise CommandValidationError("INVOICE_NOT_FOUND", "Fatura não encontrada.")
        if amount > inv_summary.remaining_cents:
            raise CommandSemanticConflictError(
                "PAYMENT_EXCEEDS_INVOICE_REMAINING",
                f"Pagamento ({format_brl(amount)}) excede o saldo em aberto da fatura ({format_brl(inv_summary.remaining_cents)}).",
                entity_refs=[("invoice", invoice_id)],
            )
        if db.get(InvoicePaymentRecord, payment_id) is not None or db.get(TransactionRecord, cash_tx_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "ID de pagamento ou lançamento já existe.")
        pay_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note")
        tx = TransactionRecord(
            id=cash_tx_id,
            type=TransactionType.INVOICE_PAYMENT.value,
            direction=CashFlowDirection.OUT.value,
            description=f"Pagamento fatura {inv_summary.card.name} ({format_year_month_short(inv_summary.invoice.cycle)})",
            amount_cents=amount,
            category_id=None,
            detail=None,
            date=pay_date,
            time=pay_time,
            note=note,
            account_id=acc_id,
            source_type="INVOICE_PAYMENT",
            source_id=payment_id,
            created_at=now,
            updated_at=now,
        )
        pay = InvoicePaymentRecord(
            id=payment_id,
            invoice_id=invoice_id,
            account_id=acc_id,
            amount_cents=amount,
            date=pay_date,
            time=pay_time,
            cash_transaction_id=cash_tx_id,
            note=note,
            created_at=now,
            updated_at=now,
        )
        db.add(tx)
        db.flush()
        db.add(pay)
        db.flush()
        collector.upsert("transaction", tx)
        collector.upsert("invoice_payment", pay)
        _recompute_invoice_allocations(db, invoice_id=invoice_id, now=now, collector=collector)
        return collector

    if command == "invoicePayment.delete":
        payment_id = _req_uuid(payload, "paymentId")
        pay = db.get(InvoicePaymentRecord, payment_id)
        if pay is None:
            raise CommandValidationError("PAYMENT_NOT_FOUND", "Pagamento não encontrado.")
        invoice_id = pay.invoice_id
        cash_tx_id = pay.cash_transaction_id
        for alloc in db.scalars(
            select(InvoiceAllocationRecord).where(InvoiceAllocationRecord.payment_id == payment_id)
        ).all():
            aid = alloc.id
            db.delete(alloc)
            collector.delete("invoice_allocation", aid)
        db.flush()
        db.delete(pay)
        db.flush()
        collector.delete("invoice_payment", payment_id)
        tx = db.get(TransactionRecord, cash_tx_id)
        if tx is not None:
            db.delete(tx)
            db.flush()
            collector.delete("transaction", cash_tx_id)
        _recompute_invoice_allocations(db, invoice_id=invoice_id, now=now, collector=collector)
        return collector

    if command == "creditAdjustment.create":
        adj_id = _req_uuid(payload, "id")
        purchase_id = _req_uuid(payload, "purchaseId")
        invoice_id = _req_uuid(payload, "invoiceId")
        amount = _req_cents(payload, "amountCents", positive=True)
        adj_date = _req_date(payload, "date")
        reason = _req_str(payload, "reason", max_len=500)
        if adj_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data do estorno não pode ser futura.")
        if db.get(CreditAdjustmentRecord, adj_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Estorno já existe.")
        snap = load_consistent_snapshot(db)
        inv_summary = next(
            (s for s in CreditCardEngine.build_invoice_summaries(snap, today) if s.invoice.id == invoice_id),
            None,
        )
        if inv_summary is None:
            raise CommandValidationError("INVOICE_NOT_FOUND", "Fatura não encontrada.")
        purchase_items = [it for it in inv_summary.items if it.purchase.id == purchase_id]
        if not purchase_items:
            raise CommandValidationError("PURCHASE_NOT_IN_INVOICE", "A compra selecionada não possui parcela nesta fatura.")
        purchase_rem = sum(it.remaining_cents for it in purchase_items)
        max_allowed = min(inv_summary.remaining_cents, purchase_rem)
        if amount > max_allowed:
            raise CommandSemanticConflictError(
                "REFUND_EXCEEDS_OPEN_BALANCE",
                f"Na V1, o estorno é limitado ao saldo ainda em aberto nesta fatura ({format_brl(max_allowed)}).",
                entity_refs=[("invoice", invoice_id), ("credit_purchase", purchase_id)],
            )
        rec = CreditAdjustmentRecord(
            id=adj_id,
            purchase_id=purchase_id,
            invoice_id=invoice_id,
            installment_id=_opt_uuid(payload, "installmentId"),
            anticipation_id=None,
            kind=CreditAdjustmentKind.REFUND.value,
            amount_cents=amount,
            date=adj_date,
            reason=reason,
            created_at=now,
            updated_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("credit_adjustment", rec)
        _recompute_invoice_allocations(db, invoice_id=invoice_id, now=now, collector=collector)
        return collector

    # ==================== LOANS ====================
    if command == "loan.create":
        loan_id = _req_uuid(payload, "id")
        if db.get(LoanRecord, loan_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Empréstimo já existe.")
        lender = _req_str(payload, "lender", max_len=120)
        name = _req_str(payload, "name", max_len=120)
        total_contracted = _req_cents(payload, "totalContractedCents", positive=True)
        principal = _opt_cents(payload, "principalCents", positive=True)
        interest_fees = _opt_cents(payload, "interestAndFeesCents")
        loan_date = _req_date(payload, "date")
        if loan_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data de contratação não pode ser futura.")
        loan_time = parse_opt_time(payload.get("time"))
        received_acc_id = _opt_uuid(payload, "receivedAccountId")
        default_payer_id = _opt_uuid(payload, "defaultPayerAccountId") or received_acc_id
        is_preexisting = bool(payload["isPreexisting"])
        note = _opt_str(payload, "note")
        raw_insts = payload.get("installments") or []
        if not raw_insts:
            raise CommandValidationError("VALIDATION_ERROR", "Informe ao menos uma parcela.")
        parsed_insts = []
        for item in raw_insts:
            amt = _req_cents(item, "amountCents", positive=True)
            parsed_insts.append(
                (
                    _req_uuid(item, "id"),
                    int(item["sequence"]),
                    _req_date(item, "dueDate"),
                    amt,
                    bool(item.get("isHistoricalPaid", False)),
                )
            )
        if sum(x[3] for x in parsed_insts) != total_contracted:
            raise CommandValidationError(
                "INSTALLMENT_SUM_MISMATCH",
                "A soma das parcelas deve ser exatamente igual ao valor total contratado.",
            )

        disbursement_tx_id: str | None = None
        if not is_preexisting and received_acc_id is not None and principal is not None and principal > 0:
            acc = db.get(AccountRecord, received_acc_id)
            if acc is None:
                raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta recebedora não encontrada.")
            if acc.archived:
                raise CommandValidationError("ACCOUNT_ARCHIVED", "Selecione uma conta ativa para entrada do valor.")
            if loan_date < acc.opening_date:
                raise CommandValidationError(
                    "BEFORE_OPENING_DATE",
                    f"A data do empréstimo não pode ser anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
                )
            disbursement_tx_id = _opt_uuid(payload, "disbursementTransactionId") or str(uuid.uuid4())
            if db.get(TransactionRecord, disbursement_tx_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "disbursementTransactionId já existe.")
            tx = TransactionRecord(
                id=disbursement_tx_id,
                type=TransactionType.LOAN_DISBURSEMENT.value,
                direction=CashFlowDirection.IN.value,
                description=f"Entrada de empréstimo: {name} ({lender})",
                amount_cents=principal,
                category_id=None,
                detail=None,
                date=loan_date,
                time=loan_time,
                note=note,
                account_id=received_acc_id,
                source_type="LOAN_DISBURSEMENT",
                source_id=loan_id,
                created_at=now,
                updated_at=now,
            )
            db.add(tx)
            db.flush()
            collector.upsert("transaction", tx)

        hist_count = sum(1 for x in parsed_insts if x[4])
        loan_rec = LoanRecord(
            id=loan_id,
            lender=lender,
            name=name,
            principal_cents=principal,
            total_contracted_cents=total_contracted,
            interest_and_fees_cents=interest_fees,
            date=loan_date,
            time=loan_time,
            received_account_id=received_acc_id,
            default_payer_account_id=default_payer_id,
            installment_count=len(parsed_insts),
            historical_paid_count=hist_count,
            is_preexisting=is_preexisting,
            note=note,
            disbursement_transaction_id=disbursement_tx_id,
            created_at=now,
            updated_at=now,
        )
        db.add(loan_rec)
        db.flush()
        collector.upsert("loan", loan_rec)

        for iid, seq, due_dt, amt, is_hist in parsed_insts:
            if db.get(LoanInstallmentRecord, iid) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"Parcela de empréstimo já existe: {iid}")
            inst_rec = LoanInstallmentRecord(
                id=iid,
                loan_id=loan_id,
                sequence=seq,
                due_date=due_dt,
                amount_cents=amt,
                historical_paid_cents=amt if is_hist else 0,
                created_at=now,
                updated_at=now,
            )
            db.add(inst_rec)
            db.flush()
            collector.upsert("loan_installment", inst_rec)
        return collector

    if command == "loanInstallment.update":
        inst_id = _req_uuid(payload, "installmentId")
        due_dt = _req_date(payload, "dueDate")
        new_amt = _req_cents(payload, "amountCents", positive=True)
        inst = db.get(LoanInstallmentRecord, inst_id)
        if inst is None:
            raise CommandValidationError("INSTALLMENT_NOT_FOUND", "Parcela não encontrada.")
        active_ant_for_inst = db.scalar(
            select(LoanInstallmentAnticipationItemRecord.id)
            .join(
                LoanInstallmentAnticipationRecord,
                LoanInstallmentAnticipationItemRecord.anticipation_id == LoanInstallmentAnticipationRecord.id,
            )
            .where(
                LoanInstallmentAnticipationItemRecord.installment_id == inst_id,
                LoanInstallmentAnticipationRecord.status == AnticipationStatus.ACTIVE.value,
            )
            .limit(1)
        )
        if active_ant_for_inst is not None:
            raise CommandSemanticConflictError(
                "INSTALLMENT_BELONGS_TO_ANTICIPATION",
                "Esta parcela foi quitada por uma antecipação agrupada ativa. Desfaça a antecipação antes de editar a parcela.",
                entity_refs=[("loan_installment", inst_id)],
            )
        paid = (
            sum(
                p.amount_cents
                for p in db.scalars(select(LoanPaymentRecord).where(LoanPaymentRecord.installment_id == inst_id)).all()
            )
            + inst.historical_paid_cents
        )
        adjs = sum(
            a.reduction_cents
            for a in db.scalars(select(LoanAdjustmentRecord).where(LoanAdjustmentRecord.installment_id == inst_id)).all()
        )
        if new_amt < paid + adjs:
            raise CommandValidationError(
                "AMOUNT_BELOW_PAID",
                "Novo valor não pode ser menor que o valor já pago/ajustado nesta parcela.",
            )
        inst.due_date = due_dt
        inst.amount_cents = new_amt
        inst.updated_at = now
        db.flush()
        all_insts = db.scalars(select(LoanInstallmentRecord).where(LoanInstallmentRecord.loan_id == inst.loan_id)).all()
        new_total = sum(i.amount_cents for i in all_insts)
        if new_total > MAX_CENTS:
            raise CommandValidationError("MONEY_OUT_OF_BOUNDS", "Soma das parcelas excede o limite monetário suportado.")
        loan = db.get(LoanRecord, inst.loan_id)
        if loan is None:
            raise CommandValidationError("LOAN_NOT_FOUND", "Empréstimo não encontrado.")
        loan.total_contracted_cents = new_total
        loan.updated_at = now
        db.flush()
        collector.upsert("loan_installment", inst)
        collector.upsert("loan", loan)
        return collector

    if command == "loanInstallment.pay":
        payment_id = _req_uuid(payload, "paymentId")
        cash_tx_id = _req_uuid(payload, "cashTransactionId")
        inst_id = _req_uuid(payload, "installmentId")
        acc_id = _req_uuid(payload, "accountId")
        amount = _req_cents(payload, "amountCents", positive=True)
        pay_date = _req_date(payload, "date")
        if pay_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data do pagamento não pode ser futura.")
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta pagadora não encontrada.")
        if acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Selecione uma conta pagadora ativa.")
        if pay_date < acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"Data do pagamento anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
            )
        snap = load_consistent_snapshot(db)
        inst_summary = next(
            (
                i
                for ls in LoanEngine.build_loan_summaries(snap, today)
                for i in ls.installments
                if i.installment.id == inst_id
            ),
            None,
        )
        if inst_summary is None:
            raise CommandValidationError("INSTALLMENT_NOT_FOUND", "Parcela não encontrada.")
        if amount > inst_summary.remaining_cents:
            raise CommandSemanticConflictError(
                "PAYMENT_EXCEEDS_INSTALLMENT_REMAINING",
                f"Pagamento excede o saldo pendente da parcela ({format_brl(inst_summary.remaining_cents)}).",
                entity_refs=[("loan_installment", inst_id)],
            )
        pay_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note")
        tx = TransactionRecord(
            id=cash_tx_id,
            type=TransactionType.LOAN_PAYMENT.value,
            direction=CashFlowDirection.OUT.value,
            description=f"Parcela {inst_summary.installment.sequence}/{inst_summary.loan.installment_count} — {inst_summary.loan.name}",
            amount_cents=amount,
            category_id=None,
            detail=None,
            date=pay_date,
            time=pay_time,
            note=note,
            account_id=acc_id,
            source_type="LOAN_PAYMENT",
            source_id=payment_id,
            created_at=now,
            updated_at=now,
        )
        pay = LoanPaymentRecord(
            id=payment_id,
            installment_id=inst_id,
            account_id=acc_id,
            amount_cents=amount,
            date=pay_date,
            time=pay_time,
            cash_transaction_id=cash_tx_id,
            note=note,
            created_at=now,
            updated_at=now,
        )
        db.add(tx)
        db.flush()
        db.add(pay)
        db.flush()
        collector.upsert("transaction", tx)
        collector.upsert("loan_payment", pay)
        return collector

    if command == "loanPayment.delete":
        payment_id = _req_uuid(payload, "paymentId")
        pay = db.get(LoanPaymentRecord, payment_id)
        if pay is None:
            raise CommandValidationError("PAYMENT_NOT_FOUND", "Pagamento não encontrado.")
        if pay.anticipation_id is not None:
            ant_ref = db.get(LoanInstallmentAnticipationRecord, pay.anticipation_id)
            if ant_ref is not None and ant_ref.status == AnticipationStatus.ACTIVE.value:
                raise CommandSemanticConflictError(
                    "PAYMENT_BELONGS_TO_ANTICIPATION",
                    "Este pagamento faz parte de uma antecipação agrupada de parcelas. Use 'Desfazer antecipação' para reverter toda a operação com segurança.",
                    entity_refs=[
                        ("loan_payment", payment_id),
                        ("loan_installment_anticipation", ant_ref.id),
                    ],
                )
        active_ant_for_inst = db.scalar(
            select(LoanInstallmentAnticipationRecord.id)
            .join(
                LoanInstallmentAnticipationItemRecord,
                LoanInstallmentAnticipationItemRecord.anticipation_id == LoanInstallmentAnticipationRecord.id,
            )
            .where(
                LoanInstallmentAnticipationItemRecord.installment_id == pay.installment_id,
                LoanInstallmentAnticipationRecord.status == AnticipationStatus.ACTIVE.value,
            )
            .limit(1)
        )
        if active_ant_for_inst is not None:
            raise CommandSemanticConflictError(
                "INSTALLMENT_BELONGS_TO_ANTICIPATION",
                "Esta parcela possui uma antecipação ativa vinculada. Reverta a antecipação antes de estornar pagamentos anteriores desta parcela.",
                entity_refs=[
                    ("loan_payment", payment_id),
                    ("loan_installment", pay.installment_id),
                    ("loan_installment_anticipation", active_ant_for_inst),
                ],
            )
        tx_id = pay.cash_transaction_id
        db.delete(pay)
        db.flush()
        collector.delete("loan_payment", payment_id)
        tx = db.get(TransactionRecord, tx_id)
        if tx is not None:
            db.delete(tx)
            db.flush()
            collector.delete("transaction", tx_id)
        return collector

    if command == "loan.settleEarly":
        loan_id = _req_uuid(payload, "loanId")
        acc_id = _req_uuid(payload, "accountId")
        actual_pay = _req_cents(payload, "actualPayCents", positive=True)
        settle_date = _req_date(payload, "date")
        if settle_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da quitação não pode ser futura.")
        settle_time = parse_opt_time(payload.get("time"))
        reason = _opt_str(payload, "reason", max_len=500) or "Quitação antecipada com desconto"
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta pagadora não encontrada.")
        if acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Selecione uma conta pagadora ativa.")
        if settle_date < acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"Data anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
            )
        snap = load_consistent_snapshot(db)
        loan_summary = next((ls for ls in LoanEngine.build_loan_summaries(snap, today) if ls.loan.id == loan_id), None)
        if loan_summary is None:
            raise CommandValidationError("LOAN_NOT_FOUND", "Empréstimo não encontrado.")
        try:
            plan = LoanEngine.plan_early_full_settlement(loan_summary, actual_pay)
        except ValueError as exc:
            raise CommandSemanticConflictError("INVALID_SETTLEMENT", str(exc), entity_refs=[("loan", loan_id)]) from exc

        settlement_group_id = _opt_uuid(payload, "settlementGroupId") or str(uuid.uuid4())
        pay_id_map = {
            item["installmentId"]: (str(uuid.UUID(item["paymentId"])), str(uuid.UUID(item["cashTransactionId"])))
            for item in (payload.get("payments") or [])
        }
        adj_id_map = {
            item["installmentId"]: str(uuid.UUID(item["adjustmentId"]))
            for item in (payload.get("adjustments") or [])
        }

        for inst_id, pay_amt in plan.per_installment_payment.items():
            inst_sum = next(i for i in loan_summary.installments if i.installment.id == inst_id)
            p_id, tx_id = pay_id_map.get(inst_id, (str(uuid.uuid4()), str(uuid.uuid4())))
            tx = TransactionRecord(
                id=tx_id,
                type=TransactionType.LOAN_PAYMENT.value,
                direction=CashFlowDirection.OUT.value,
                description=f"Quitação antecipada {inst_sum.installment.sequence}/{loan_summary.loan.installment_count} — {loan_summary.loan.name}",
                amount_cents=pay_amt,
                category_id=None,
                detail=None,
                date=settle_date,
                time=settle_time,
                note=reason,
                account_id=acc_id,
                source_type="LOAN_PAYMENT",
                source_id=p_id,
                created_at=now,
                updated_at=now,
            )
            pay = LoanPaymentRecord(
                id=p_id,
                installment_id=inst_id,
                account_id=acc_id,
                settlement_group_id=settlement_group_id,
                amount_cents=pay_amt,
                date=settle_date,
                time=settle_time,
                cash_transaction_id=tx_id,
                note=reason,
                created_at=now,
                updated_at=now,
            )
            db.add(tx)
            db.flush()
            db.add(pay)
            db.flush()
            collector.upsert("transaction", tx)
            collector.upsert("loan_payment", pay)

        for inst_id, disc_amt in plan.per_installment_discount.items():
            adj_id = adj_id_map.get(inst_id, str(uuid.uuid4()))
            adj = LoanAdjustmentRecord(
                id=adj_id,
                loan_id=loan_id,
                installment_id=inst_id,
                settlement_group_id=settlement_group_id,
                reduction_cents=disc_amt,
                date=settle_date,
                reason=reason,
                created_at=now,
                updated_at=now,
            )
            db.add(adj)
            db.flush()
            collector.upsert("loan_adjustment", adj)
        return collector

    if command == "loan.anticipateInstallments":
        ant_id = _req_uuid(payload, "id")
        loan_id = _req_uuid(payload, "loanId")
        acc_id = _req_uuid(payload, "accountId")
        raw_inst_ids = _opt_uuid_list(payload, "installmentIds")
        if not raw_inst_ids:
            raise CommandValidationError(
                "EMPTY_INSTALLMENT_SELECTION",
                "Selecione ao menos uma parcela em aberto para antecipar.",
            )
        if len(raw_inst_ids) != len(set(raw_inst_ids)):
            raise CommandValidationError(
                "DUPLICATE_INSTALLMENT_SELECTION",
                "A seleção contém parcelas duplicadas.",
            )
        actual_pay = _req_cents(payload, "actualPayCents", positive=True)
        ant_date = _req_date(payload, "date")
        if ant_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da antecipação não pode ser futura.")
        ant_time = parse_opt_time(payload.get("time"))
        note = _opt_str(payload, "note", max_len=500)
        reason_label = note or "Antecipação parcial de parcelas"

        raw_items_meta = payload.get("items")
        item_ids_map: dict[str, tuple[str, str | None, str | None, str | None]] = {}
        if raw_items_meta is not None:
            if not isinstance(raw_items_meta, list):
                raise CommandValidationError("VALIDATION_ERROR", "Campo 'items' deve ser uma lista.")
            for raw_it in raw_items_meta:
                if not isinstance(raw_it, dict):
                    raise CommandValidationError("VALIDATION_ERROR", "Cada item de 'items' deve ser um objeto.")
                i_inst_id = _req_uuid(raw_it, "installmentId")
                i_row_id = _opt_uuid(raw_it, "id") or str(uuid.uuid4())
                i_pay_id = _opt_uuid(raw_it, "paymentId")
                i_tx_id = _opt_uuid(raw_it, "cashTransactionId")
                i_adj_id = _opt_uuid(raw_it, "adjustmentId")
                item_ids_map[i_inst_id] = (i_row_id, i_pay_id, i_tx_id, i_adj_id)

        if db.get(LoanInstallmentAnticipationRecord, ant_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Antecipação de empréstimo já existe.")
        acc = db.get(AccountRecord, acc_id)
        if acc is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta pagadora não encontrada.")
        if acc.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Selecione uma conta pagadora ativa.")
        if ant_date < acc.opening_date:
            raise CommandValidationError(
                "BEFORE_OPENING_DATE",
                f"Data anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
            )

        snap = load_consistent_snapshot(db)
        loan_summary = next((ls for ls in LoanEngine.build_loan_summaries(snap, today) if ls.loan.id == loan_id), None)
        if loan_summary is None:
            raise CommandValidationError("LOAN_NOT_FOUND", "Empréstimo não encontrado.")

        inst_by_id = {i.installment.id: i for i in loan_summary.installments}
        active_loan_ant_inst_ids = {
            row.installment_id
            for row in db.scalars(
                select(LoanInstallmentAnticipationItemRecord)
                .join(
                    LoanInstallmentAnticipationRecord,
                    LoanInstallmentAnticipationItemRecord.anticipation_id == LoanInstallmentAnticipationRecord.id,
                )
                .where(
                    LoanInstallmentAnticipationRecord.loan_id == loan_id,
                    LoanInstallmentAnticipationRecord.status == AnticipationStatus.ACTIVE.value,
                )
            ).all()
        }
        for iid in raw_inst_ids:
            inst_sum = inst_by_id.get(iid)
            if inst_sum is None:
                existing_other = db.get(LoanInstallmentRecord, iid)
                if existing_other is not None:
                    raise CommandValidationError(
                        "INSTALLMENT_LOAN_MISMATCH",
                        "Uma das parcelas selecionadas não pertence a este empréstimo.",
                        details={"installmentId": iid},
                    )
                raise CommandValidationError(
                    "INSTALLMENT_NOT_FOUND",
                    "Parcela de empréstimo não encontrada.",
                    details={"installmentId": iid},
                )
            if iid in active_loan_ant_inst_ids:
                raise CommandSemanticConflictError(
                    "INSTALLMENT_ALREADY_ANTICIPATED",
                    f"A parcela {inst_sum.installment.sequence}/{loan_summary.total_installment_count} já pertence a uma antecipação ativa.",
                    entity_refs=[("loan", loan_id), ("loan_installment", iid)],
                )
            if inst_sum.remaining_cents <= 0:
                raise CommandValidationError(
                    "INSTALLMENT_ALREADY_PAID",
                    f"A parcela {inst_sum.installment.sequence}/{loan_summary.total_installment_count} já está quitada.",
                    details={"installmentId": iid, "sequence": inst_sum.installment.sequence},
                )

        nominal_total = sum(inst_by_id[iid].remaining_cents for iid in raw_inst_ids)
        if actual_pay > nominal_total:
            raise CommandValidationError(
                "INVALID_DISCOUNT",
                f"O valor efetivamente pago ({format_brl(actual_pay)}) não pode exceder a soma das parcelas selecionadas ({format_brl(nominal_total)}).",
                details={"nominalTotalCents": str(nominal_total), "actualPayCents": str(actual_pay)},
            )

        plan = LoanEngine.plan_partial_anticipation(loan_summary, raw_inst_ids, actual_pay)

        ant_rec = LoanInstallmentAnticipationRecord(
            id=ant_id,
            loan_id=loan_id,
            account_id=acc_id,
            date=ant_date,
            time=ant_time,
            nominal_total_cents=plan.nominal_total_cents,
            actual_pay_cents=plan.actual_pay_cents,
            discount_cents=plan.total_discount_cents,
            note=note,
            status=AnticipationStatus.ACTIVE.value,
            reversed_at=None,
            reversal_reason=None,
            created_at=now,
            updated_at=now,
        )
        db.add(ant_rec)
        db.flush()
        collector.upsert("loan_installment_anticipation", ant_rec)

        for p_item in plan.items:
            row_id, cand_pay_id, cand_tx_id, cand_adj_id = item_ids_map.get(
                p_item.installment_id, (str(uuid.uuid4()), None, None, None)
            )
            if db.get(LoanInstallmentAnticipationItemRecord, row_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"ID de item de antecipação já existe: {row_id}")

            created_pay_id: str | None = None
            created_tx_id: str | None = None
            created_adj_id: str | None = None

            if p_item.paid_cents > 0:
                p_id = cand_pay_id or str(uuid.uuid4())
                tx_id = cand_tx_id or str(uuid.uuid4())
                if db.get(LoanPaymentRecord, p_id) is not None or db.get(TransactionRecord, tx_id) is not None:
                    raise CommandValidationError("DUPLICATE_ID", "ID de pagamento ou transação já existe.")
                tx = TransactionRecord(
                    id=tx_id,
                    type=TransactionType.LOAN_PAYMENT.value,
                    direction=CashFlowDirection.OUT.value,
                    description=f"Antecipação parcela {p_item.sequence}/{loan_summary.loan.installment_count} — {loan_summary.loan.name}",
                    amount_cents=p_item.paid_cents,
                    category_id=None,
                    detail=None,
                    date=ant_date,
                    time=ant_time,
                    note=reason_label,
                    account_id=acc_id,
                    source_type="LOAN_PAYMENT",
                    source_id=p_id,
                    created_at=now,
                    updated_at=now,
                )
                pay = LoanPaymentRecord(
                    id=p_id,
                    installment_id=p_item.installment_id,
                    account_id=acc_id,
                    anticipation_id=ant_rec.id,
                    amount_cents=p_item.paid_cents,
                    date=ant_date,
                    time=ant_time,
                    cash_transaction_id=tx_id,
                    note=reason_label,
                    created_at=now,
                    updated_at=now,
                )
                db.add(tx)
                db.flush()
                db.add(pay)
                db.flush()
                collector.upsert("transaction", tx)
                collector.upsert("loan_payment", pay)
                created_pay_id = p_id
                created_tx_id = tx_id

            if p_item.discount_cents > 0:
                adj_id = cand_adj_id or str(uuid.uuid4())
                if db.get(LoanAdjustmentRecord, adj_id) is not None:
                    raise CommandValidationError("DUPLICATE_ID", f"ID de ajuste já existe: {adj_id}")
                adj = LoanAdjustmentRecord(
                    id=adj_id,
                    loan_id=loan_id,
                    installment_id=p_item.installment_id,
                    anticipation_id=ant_rec.id,
                    reduction_cents=p_item.discount_cents,
                    date=ant_date,
                    reason=reason_label,
                    created_at=now,
                    updated_at=now,
                )
                db.add(adj)
                db.flush()
                collector.upsert("loan_adjustment", adj)
                created_adj_id = adj_id

            item_rec = LoanInstallmentAnticipationItemRecord(
                id=row_id,
                anticipation_id=ant_rec.id,
                installment_id=p_item.installment_id,
                sequence=p_item.sequence,
                due_date=p_item.due_date,
                nominal_remaining_cents=p_item.nominal_remaining_cents,
                paid_cents=p_item.paid_cents,
                discount_cents=p_item.discount_cents,
                payment_id=created_pay_id,
                cash_transaction_id=created_tx_id,
                adjustment_id=created_adj_id,
                created_at=now,
            )
            db.add(item_rec)
            db.flush()
            collector.upsert("loan_installment_anticipation_item", item_rec)

        return collector

    if command == "loan.reverseAnticipation":
        ant_id = _req_uuid(payload, "anticipationId")
        loan_id_opt = _opt_uuid(payload, "loanId")
        reason = _opt_str(payload, "reason", max_len=500)

        ant = db.get(LoanInstallmentAnticipationRecord, ant_id)
        if ant is None:
            raise CommandValidationError("ANTICIPATION_NOT_FOUND", "Antecipação de empréstimo não encontrada.")
        if loan_id_opt is not None and ant.loan_id != loan_id_opt:
            raise CommandValidationError(
                "ANTICIPATION_LOAN_MISMATCH",
                "A antecipação informada não pertence a este empréstimo.",
            )

        block = evaluate_loan_anticipation_reversal_block(db, ant)
        if block is not None:
            code, msg = block
            raise CommandSemanticConflictError(
                code,
                msg,
                entity_refs=[("loan_installment_anticipation", ant.id), ("loan", ant.loan_id)],
            )

        # Delete ONLY payments, cash transactions, and discount adjustments belonging to this anticipation
        ant_payments = db.scalars(
            select(LoanPaymentRecord).where(LoanPaymentRecord.anticipation_id == ant.id)
        ).all()
        tx_ids_to_delete: list[str] = []
        for pay in ant_payments:
            pid = pay.id
            tx_ids_to_delete.append(pay.cash_transaction_id)
            db.delete(pay)
            collector.delete("loan_payment", pid)
        db.flush()
        for tid in tx_ids_to_delete:
            tx = db.get(TransactionRecord, tid)
            if tx is not None:
                db.delete(tx)
                collector.delete("transaction", tid)
        db.flush()

        ant_adjs = db.scalars(
            select(LoanAdjustmentRecord).where(LoanAdjustmentRecord.anticipation_id == ant.id)
        ).all()
        for adj in ant_adjs:
            aid = adj.id
            db.delete(adj)
            collector.delete("loan_adjustment", aid)
        db.flush()

        # Non-destructive history update
        ant.status = AnticipationStatus.REVERSED.value
        ant.reversed_at = now
        ant.reversal_reason = reason
        ant.updated_at = now
        db.flush()
        collector.upsert("loan_installment_anticipation", ant)
        return collector

    if command == "loan.delete":
        loan_id = _req_uuid(payload, "loanId")
        loan = db.get(LoanRecord, loan_id)
        if loan is None:
            raise CommandValidationError("LOAN_NOT_FOUND", "Empréstimo não encontrado.")
        loan_ants = db.scalars(
            select(LoanInstallmentAnticipationRecord).where(LoanInstallmentAnticipationRecord.loan_id == loan_id)
        ).all()
        if any(a.status == AnticipationStatus.ACTIVE.value for a in loan_ants):
            raise CommandSemanticConflictError(
                "LOAN_HAS_ACTIVE_ANTICIPATION",
                "Este empréstimo possui antecipação ativa. Reverta a antecipação antes de excluí-lo.",
                entity_refs=[("loan", loan_id)],
            )
        insts = db.scalars(select(LoanInstallmentRecord).where(LoanInstallmentRecord.loan_id == loan_id)).all()
        inst_ids = [i.id for i in insts]
        if inst_ids and db.scalar(
            select(LoanPaymentRecord.id).where(LoanPaymentRecord.installment_id.in_(inst_ids)).limit(1)
        ) is not None:
            raise CommandValidationError(
                "LOAN_HAS_PAYMENTS",
                "Exclua os pagamentos vinculados a este empréstimo antes de removê-lo.",
            )
        for adj in db.scalars(select(LoanAdjustmentRecord).where(LoanAdjustmentRecord.loan_id == loan_id)).all():
            aid = adj.id
            db.delete(adj)
            collector.delete("loan_adjustment", aid)
        db.flush()
        for ant in loan_ants:
            for ait in db.scalars(
                select(LoanInstallmentAnticipationItemRecord).where(
                    LoanInstallmentAnticipationItemRecord.anticipation_id == ant.id
                )
            ).all():
                ait_id = ait.id
                db.delete(ait)
                collector.delete("loan_installment_anticipation_item", ait_id)
            db.flush()
            ant_id = ant.id
            db.delete(ant)
            collector.delete("loan_installment_anticipation", ant_id)
        db.flush()
        for inst in insts:
            iid = inst.id
            db.delete(inst)
            collector.delete("loan_installment", iid)
        db.flush()
        disb_tx_id = loan.disbursement_transaction_id
        db.delete(loan)
        db.flush()
        collector.delete("loan", loan_id)
        if disb_tx_id is not None:
            tx = db.get(TransactionRecord, disb_tx_id)
            if tx is not None:
                db.delete(tx)
                db.flush()
                collector.delete("transaction", disb_tx_id)
        return collector

    # ==================== RECURRING RULES & OCCURRENCES ====================
    if command in ("recurringRule.create", "recurringRule.update"):
        rule_id = _req_uuid(payload, "id")
        cat_type = CategoryType(payload["type"])
        pay_method = RecurringPaymentMethod(payload["paymentMethod"])
        desc = _req_str(payload, "description")
        expected_amt = _req_cents(payload, "expectedAmountCents", positive=True)
        cat_id = _req_uuid(payload, "categoryId")
        detail = _opt_str(payload, "detail", max_len=255)
        acc_id = _opt_uuid(payload, "accountId")
        card_id = _opt_uuid(payload, "cardId")
        freq = RecurringFrequency(payload["frequency"])
        interval_val = int(payload.get("intervalValue", 1))
        if interval_val < 1:
            raise CommandValidationError("VALIDATION_ERROR", "Intervalo deve ser pelo menos 1.")
        start_dt = _req_date(payload, "startDate")
        end_dt = _opt_date(payload, "endDate")
        if end_dt is not None and end_dt < start_dt:
            raise CommandValidationError("VALIDATION_ERROR", "Data final anterior ao início.")
        active = bool(payload.get("active", True))
        note = _opt_str(payload, "note")
        schedule_mode, bd_adjustment, bd_index, holiday_calendar = _parse_recurring_calendar_policy(payload, freq)
        auto_generate = _resolve_auto_generate(payload, is_device_push=is_device_push)
        horizon_months = _resolve_horizon_months(payload)

        if pay_method == RecurringPaymentMethod.CREDIT_CARD:
            if cat_type != CategoryType.EXPENSE:
                raise CommandValidationError("VALIDATION_ERROR", "Recorrência em cartão só é permitida para despesas.")
            if not card_id or db.get(CreditCardRecord, card_id) is None:
                raise CommandValidationError("CARD_NOT_FOUND", "Selecione um cartão de crédito válido.")
            acc_id = None
        else:
            if not acc_id or db.get(AccountRecord, acc_id) is None:
                raise CommandValidationError("ACCOUNT_NOT_FOUND", "Selecione uma conta válida.")
            card_id = None

        cat = db.get(CategoryRecord, cat_id)
        if cat is None or cat.type != cat_type.value:
            raise CommandValidationError("CATEGORY_INVALID", "Categoria incompatível ou inexistente.")

        if command == "recurringRule.create":
            if db.get(RecurringRuleRecord, rule_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Regra recorrente já existe.")
            rec = RecurringRuleRecord(
                id=rule_id,
                type=cat_type.value,
                payment_method=pay_method.value,
                description=desc,
                expected_amount_cents=expected_amt,
                category_id=cat_id,
                detail=detail,
                account_id=acc_id,
                card_id=card_id,
                frequency=freq.value,
                interval_value=interval_val,
                start_date=start_dt,
                end_date=end_dt,
                active=active,
                note=note,
                schedule_mode=schedule_mode.value,
                business_day_adjustment=bd_adjustment.value,
                business_day_index=bd_index,
                holiday_calendar=holiday_calendar.value,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("recurring_rule", rec)

            explicit_occs = payload.get("occurrences")
            if isinstance(explicit_occs, list):
                dom_rule = _recurring_rule_record_to_domain(rec)
                seen_planned: set[date] = set()
                for item in explicit_occs:
                    planned_dt = _req_date(item, "plannedDate")
                    if planned_dt in seen_planned:
                        continue
                    occ_id = _req_uuid(item, "id")
                    eff_dt = _opt_date(item, "effectiveDate") or PlanningEngine.compute_effective_date(
                        dom_rule, planned_dt
                    )
                    amt = _req_cents(item, "plannedAmountCents", positive=True)
                    occ = RecurringOccurrenceRecord(
                        id=occ_id,
                        rule_id=rule_id,
                        planned_date=planned_dt,
                        effective_date=eff_dt,
                        planned_amount_cents=amt,
                        status=OccurrenceStatus.PLANNED.value,
                        realized_source_type=None,
                        realized_source_id=None,
                        override_description=None,
                        override_note=None,
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(occ)
                    db.flush()
                    collector.upsert("recurring_occurrence", occ)
                    seen_planned.add(planned_dt)
            elif auto_generate and rec.active:
                _generate_missing_occurrences_for_rule(
                    db,
                    rule=rec,
                    today=today,
                    now=now,
                    collector=collector,
                    horizon_months=horizon_months,
                )
        else:
            rec = db.get(RecurringRuleRecord, rule_id)
            if rec is None:
                raise CommandValidationError("RULE_NOT_FOUND", "Recorrência não encontrada.")
            old_start_date = rec.start_date
            rec.type = cat_type.value
            rec.payment_method = pay_method.value
            rec.description = desc
            rec.expected_amount_cents = expected_amt
            rec.category_id = cat_id
            rec.detail = detail
            rec.account_id = acc_id
            rec.card_id = card_id
            rec.frequency = freq.value
            rec.interval_value = interval_val
            rec.start_date = start_dt
            rec.end_date = end_dt
            rec.active = active
            rec.note = note
            rec.schedule_mode = schedule_mode.value
            rec.business_day_adjustment = bd_adjustment.value
            rec.business_day_index = bd_index
            rec.holiday_calendar = holiday_calendar.value
            rec.updated_at = now
            db.flush()
            collector.upsert("recurring_rule", rec)

            explicit_regen_from = _opt_date(payload, "regenerateFromDate")
            apply_to_all_pending = bool(
                payload.get("applyToAllPending", explicit_regen_from is None and not is_device_push)
            )
            if explicit_regen_from is not None:
                regen_from = explicit_regen_from
            elif apply_to_all_pending:
                regen_from = min(old_start_date, start_dt)
            else:
                regen_from = today

            dom_rule = _recurring_rule_record_to_domain(rec)
            horizon_end = PlanningEngine.compute_generation_horizon_end(dom_rule, today, horizon_months)
            new_pairs = PlanningEngine.generate_planned_occurrences_in_range(
                dom_rule,
                dom_rule.start_date,
                horizon_end,
                max_occurrences=PlanningEngine.MAX_MATERIALIZED_OCCURRENCES,
            )
            new_schedule_map = {planned_dt: eff_dt for planned_dt, eff_dt in new_pairs}

            planned_stmt = select(RecurringOccurrenceRecord).where(
                RecurringOccurrenceRecord.rule_id == rule_id,
                RecurringOccurrenceRecord.status == OccurrenceStatus.PLANNED.value,
            )
            if not apply_to_all_pending:
                planned_stmt = planned_stmt.where(RecurringOccurrenceRecord.planned_date >= regen_from)

            for old_occ in db.scalars(planned_stmt).all():
                if auto_generate and old_occ.planned_date in new_schedule_map:
                    new_eff = new_schedule_map[old_occ.planned_date]
                    if old_occ.effective_date != new_eff or old_occ.planned_amount_cents != expected_amt:
                        old_occ.effective_date = new_eff
                        old_occ.planned_amount_cents = expected_amt
                        old_occ.updated_at = now
                        db.flush()
                        collector.upsert("recurring_occurrence", old_occ)
                else:
                    oid = old_occ.id
                    db.delete(old_occ)
                    collector.delete("recurring_occurrence", oid)
            db.flush()

            if auto_generate and rec.active:
                _generate_missing_occurrences_for_rule(
                    db,
                    rule=rec,
                    today=today,
                    now=now,
                    collector=collector,
                    horizon_months=horizon_months,
                    range_start_override=None if apply_to_all_pending else max(dom_rule.start_date, regen_from),
                )
        return collector

    if command == "recurringRule.setActive":
        rule_id = _req_uuid(payload, "id")
        rec = db.get(RecurringRuleRecord, rule_id)
        if rec is None:
            raise CommandValidationError("RULE_NOT_FOUND", "Recorrência não encontrada.")
        rec.active = bool(payload["active"])
        rec.updated_at = now
        db.flush()
        collector.upsert("recurring_rule", rec)
        auto_generate = _resolve_auto_generate(payload, is_device_push=is_device_push)
        if rec.active and auto_generate:
            horizon_months = _resolve_horizon_months(payload)
            _generate_missing_occurrences_for_rule(
                db,
                rule=rec,
                today=today,
                now=now,
                collector=collector,
                horizon_months=horizon_months,
            )
        return collector

    if command == "recurringRule.delete":
        rule_id = _req_uuid(payload, "id")
        mode = str(payload.get("mode") or "KEEP_HISTORY")
        if mode not in ("KEEP_HISTORY", "DELETE_ALL_HISTORY"):
            raise CommandValidationError(
                "VALIDATION_ERROR",
                "mode deve ser 'KEEP_HISTORY' ou 'DELETE_ALL_HISTORY'.",
            )
        if mode == "DELETE_ALL_HISTORY" and payload.get("confirmDeleteHistory") is not True:
            raise CommandValidationError(
                "CONFIRMATION_REQUIRED",
                "Confirmação explícita (confirmDeleteHistory=true) obrigatória para excluir todo o histórico financeiro.",
            )

        rule = db.get(RecurringRuleRecord, rule_id)
        if rule is None:
            raise CommandValidationError("RULE_NOT_FOUND", "Recorrência não encontrada.")

        occs = db.scalars(
            select(RecurringOccurrenceRecord).where(RecurringOccurrenceRecord.rule_id == rule_id)
        ).all()

        if mode == "KEEP_HISTORY":
            for occ in occs:
                if (
                    occ.status == OccurrenceStatus.REALIZED.value
                    and occ.realized_source_type == "TRANSACTION"
                    and occ.realized_source_id
                ):
                    tx = db.get(TransactionRecord, occ.realized_source_id)
                    if tx is not None and tx.source_type == "RECURRING" and tx.source_id == occ.id:
                        tx.source_type = None
                        tx.source_id = None
                        tx.updated_at = now
                        db.flush()
                        collector.upsert("transaction", tx)
            for occ in occs:
                oid = occ.id
                db.delete(occ)
                collector.delete("recurring_occurrence", oid)
            db.flush()
            db.delete(rule)
            db.flush()
            collector.delete("recurring_rule", rule_id)
            return collector

        # mode == "DELETE_ALL_HISTORY"
        tx_ids_to_delete: list[str] = []
        purchase_ids_to_delete: list[str] = []
        for occ in occs:
            if occ.status != OccurrenceStatus.REALIZED.value or not occ.realized_source_id:
                continue
            if occ.realized_source_type == "TRANSACTION":
                if occ.realized_source_id not in tx_ids_to_delete:
                    tx_ids_to_delete.append(occ.realized_source_id)
            elif occ.realized_source_type == "CREDIT_PURCHASE":
                if occ.realized_source_id not in purchase_ids_to_delete:
                    purchase_ids_to_delete.append(occ.realized_source_id)

        # Pre-validate all realized linked records before any destructive change
        txs_to_delete: list[TransactionRecord] = []
        for tx_id in tx_ids_to_delete:
            tx = db.get(TransactionRecord, tx_id)
            if tx is None:
                continue
            if tx.type not in (TransactionType.RECEIPT.value, TransactionType.DIRECT_EXPENSE.value):
                raise CommandValidationError(
                    "MANAGED_BY_SOURCE",
                    "Um lançamento vinculado a esta recorrência é controlado por outro módulo e não pode ser excluído aqui.",
                )
            txs_to_delete.append(tx)

        purchases_to_delete: list[CreditPurchaseRecord] = []
        for pid in purchase_ids_to_delete:
            purchase = db.get(CreditPurchaseRecord, pid)
            if purchase is None:
                continue
            inst_ids = [
                i.id
                for i in db.scalars(
                    select(CreditInstallmentRecord).where(CreditInstallmentRecord.purchase_id == pid)
                ).all()
            ]
            if inst_ids and db.scalar(
                select(InvoiceAllocationRecord.id).where(InvoiceAllocationRecord.installment_id.in_(inst_ids)).limit(1)
            ) is not None:
                raise CommandSemanticConflictError(
                    "PURCHASE_HAS_PAYMENTS",
                    "Não é possível excluir todo o histórico porque existe compra no cartão já paga em fatura. Use a exclusão preservando o histórico ou estorne o pagamento primeiro.",
                    entity_refs=[("credit_purchase", pid)],
                )
            purchases_to_delete.append(purchase)

        # Delete occurrences first (child), then rule (parent), then linked financial entries
        for occ in occs:
            oid = occ.id
            db.delete(occ)
            collector.delete("recurring_occurrence", oid)
        db.flush()

        db.delete(rule)
        db.flush()
        collector.delete("recurring_rule", rule_id)

        for tx in txs_to_delete:
            tid = tx.id
            db.delete(tx)
            db.flush()
            collector.delete("transaction", tid)

        for purchase in purchases_to_delete:
            _delete_credit_purchase_cascade(db, purchase=purchase, collector=collector)

        return collector

    if command == "recurringOccurrence.generate":
        rule_id = _req_uuid(payload, "ruleId")
        rule = db.get(RecurringRuleRecord, rule_id)
        if rule is None:
            raise CommandValidationError("RULE_NOT_FOUND", "Recorrência não encontrada.")
        explicit_occs = payload.get("occurrences")
        if explicit_occs is None:
            horizon_months = _resolve_horizon_months(payload)
            _generate_missing_occurrences_for_rule(
                db,
                rule=rule,
                today=today,
                now=now,
                collector=collector,
                horizon_months=horizon_months,
            )
            return collector

        dom_rule = _recurring_rule_record_to_domain(rule)
        existing_dates = {
            o.planned_date
            for o in db.scalars(select(RecurringOccurrenceRecord).where(RecurringOccurrenceRecord.rule_id == rule_id)).all()
        }
        for item in explicit_occs:
            planned_dt = _req_date(item, "plannedDate")
            if planned_dt in existing_dates:
                continue
            occ_id = _req_uuid(item, "id")
            if db.get(RecurringOccurrenceRecord, occ_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", f"ID de ocorrência já existe: {occ_id}")
            eff_dt = _opt_date(item, "effectiveDate") or PlanningEngine.compute_effective_date(dom_rule, planned_dt)
            amt = _req_cents(item, "plannedAmountCents", positive=True)
            occ = RecurringOccurrenceRecord(
                id=occ_id,
                rule_id=rule_id,
                planned_date=planned_dt,
                effective_date=eff_dt,
                planned_amount_cents=amt,
                status=OccurrenceStatus.PLANNED.value,
                realized_source_type=None,
                realized_source_id=None,
                override_description=None,
                override_note=None,
                created_at=now,
                updated_at=now,
            )
            db.add(occ)
            db.flush()
            collector.upsert("recurring_occurrence", occ)
            existing_dates.add(planned_dt)
        return collector

    if command == "recurringOccurrence.confirm":
        occ_id = _req_uuid(payload, "occurrenceId")
        actual_amt = _req_cents(payload, "actualAmountCents", positive=True)
        actual_dt = _req_date(payload, "actualDate")
        if actual_dt > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "Não é permitido confirmar uma ocorrência em data futura.")
        actual_time = parse_opt_time(payload.get("actualTime"))
        occ = db.get(RecurringOccurrenceRecord, occ_id)
        if occ is None:
            raise CommandValidationError("OCCURRENCE_NOT_FOUND", "Ocorrência não encontrada.")
        if occ.status != OccurrenceStatus.PLANNED.value:
            raise CommandSemanticConflictError(
                "OCCURRENCE_ALREADY_PROCESSED",
                f"Esta ocorrência já foi processada ({occ.status}) e não pode ser confirmada novamente.",
                entity_refs=[("recurring_occurrence", occ_id)],
            )
        rule = db.get(RecurringRuleRecord, occ.rule_id)
        if rule is None:
            raise CommandValidationError("RULE_NOT_FOUND", "Regra recorrente não encontrada.")
        desc = _opt_str(payload, "overrideDescription", max_len=255) or occ.override_description or rule.description

        if rule.payment_method == RecurringPaymentMethod.CREDIT_CARD.value:
            if not rule.card_id:
                raise CommandValidationError("CARD_NOT_FOUND", "Cartão não configurado na recorrência.")
            card = db.get(CreditCardRecord, rule.card_id)
            if card is None or card.archived:
                raise CommandValidationError("CARD_ARCHIVED", "Cartão inexistente ou arquivado.")
            cycle = CreditCardEngine.determine_default_first_cycle(actual_dt, card.closing_day, card.due_day)
            purchase_id = _opt_uuid(payload, "createdPurchaseId") or str(uuid.uuid4())
            inst_id = _opt_uuid(payload, "createdInstallmentId") or str(uuid.uuid4())
            inv_cand = payload.get("invoiceCandidate")
            inv_cands = {inv_cand["cycle"]: str(uuid.UUID(inv_cand["id"]))} if isinstance(inv_cand, dict) else {}

            purchase = CreditPurchaseRecord(
                id=purchase_id,
                card_id=card.id,
                category_id=rule.category_id,
                description=desc,
                detail=rule.detail,
                total_cents=actual_amt,
                date=actual_dt,
                time=actual_time,
                installment_count=1,
                first_cycle=str(cycle.cycle),
                historical_paid_count=0,
                note=occ.override_note or rule.note,
                created_at=now,
                updated_at=now,
            )
            db.add(purchase)
            db.flush()
            collector.upsert("credit_purchase", purchase)
            _create_installments_and_invoices(
                db,
                purchase_id=purchase_id,
                card=card,
                total_cents=actual_amt,
                installment_count=1,
                first_cycle=cycle.cycle,
                historical_paid_count=0,
                installment_ids=[inst_id],
                invoice_candidates=inv_cands,
                now=now,
                collector=collector,
            )
            occ.effective_date = actual_dt
            occ.planned_amount_cents = actual_amt
            occ.status = OccurrenceStatus.REALIZED.value
            occ.realized_source_type = "CREDIT_PURCHASE"
            occ.realized_source_id = purchase_id
            occ.updated_at = now
            db.flush()
            collector.upsert("recurring_occurrence", occ)
        else:
            if not rule.account_id:
                raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não configurada na recorrência.")
            acc = db.get(AccountRecord, rule.account_id)
            if acc is None or acc.archived:
                raise CommandValidationError("ACCOUNT_ARCHIVED", "Conta inexistente ou arquivada.")
            if actual_dt < acc.opening_date:
                raise CommandValidationError(
                    "BEFORE_OPENING_DATE",
                    f"Data efetiva anterior ao saldo inicial da conta ({format_date_br(acc.opening_date)}).",
                )
            tx_id = _opt_uuid(payload, "createdTransactionId") or str(uuid.uuid4())
            is_income = rule.type == CategoryType.INCOME.value
            tx = TransactionRecord(
                id=tx_id,
                type=TransactionType.RECEIPT.value if is_income else TransactionType.DIRECT_EXPENSE.value,
                direction=CashFlowDirection.IN.value if is_income else CashFlowDirection.OUT.value,
                description=desc,
                amount_cents=actual_amt,
                category_id=rule.category_id,
                detail=rule.detail,
                date=actual_dt,
                time=actual_time,
                note=occ.override_note or rule.note,
                account_id=acc.id,
                source_type="RECURRING",
                source_id=occ.id,
                created_at=now,
                updated_at=now,
            )
            db.add(tx)
            db.flush()
            collector.upsert("transaction", tx)
            occ.effective_date = actual_dt
            occ.planned_amount_cents = actual_amt
            occ.status = OccurrenceStatus.REALIZED.value
            occ.realized_source_type = "TRANSACTION"
            occ.realized_source_id = tx_id
            occ.updated_at = now
            db.flush()
            collector.upsert("recurring_occurrence", occ)
        return collector

    if command == "recurringOccurrence.revert":
        occ_id = _req_uuid(payload, "occurrenceId")
        occ = db.get(RecurringOccurrenceRecord, occ_id)
        if occ is None:
            raise CommandValidationError("OCCURRENCE_NOT_FOUND", "Ocorrência não encontrada.")
        if occ.status != OccurrenceStatus.REALIZED.value:
            raise CommandSemanticConflictError(
                "OCCURRENCE_NOT_REALIZED",
                f"Somente ocorrências confirmadas podem ser revertidas (status atual: {occ.status}).",
                entity_refs=[("recurring_occurrence", occ_id)],
            )

        src_type = occ.realized_source_type
        src_id = occ.realized_source_id
        delete_linked_external = bool(payload.get("deleteLinkedSource", False))

        tx_to_delete: TransactionRecord | None = None
        purchase_to_delete: CreditPurchaseRecord | None = None

        if src_type == "TRANSACTION" and src_id:
            tx = db.get(TransactionRecord, src_id)
            if tx is not None:
                is_created_by_occ = tx.source_type == "RECURRING" and tx.source_id == occ.id
                if is_created_by_occ or delete_linked_external:
                    if tx.type not in (TransactionType.RECEIPT.value, TransactionType.DIRECT_EXPENSE.value):
                        raise CommandValidationError(
                            "MANAGED_BY_SOURCE",
                            "O lançamento associado é controlado por outro módulo e não pode ser revertido aqui.",
                        )
                    tx_to_delete = tx
        elif src_type == "CREDIT_PURCHASE" and src_id:
            purchase = db.get(CreditPurchaseRecord, src_id)
            if purchase is not None:
                inst_ids = [
                    i.id
                    for i in db.scalars(
                        select(CreditInstallmentRecord).where(CreditInstallmentRecord.purchase_id == purchase.id)
                    ).all()
                ]
                if inst_ids and db.scalar(
                    select(InvoiceAllocationRecord.id)
                    .where(InvoiceAllocationRecord.installment_id.in_(inst_ids))
                    .limit(1)
                ) is not None:
                    raise CommandSemanticConflictError(
                        "PURCHASE_HAS_PAYMENTS",
                        "Não é possível reverter ocorrência cuja compra no cartão já possui pagamento de fatura. Estorne o pagamento primeiro.",
                        entity_refs=[("credit_purchase", purchase.id), ("recurring_occurrence", occ_id)],
                    )
                purchase_to_delete = purchase

        occ.status = OccurrenceStatus.PLANNED.value
        occ.realized_source_type = None
        occ.realized_source_id = None
        occ.updated_at = now
        db.flush()
        collector.upsert("recurring_occurrence", occ)

        if tx_to_delete is not None:
            tid = tx_to_delete.id
            db.delete(tx_to_delete)
            db.flush()
            collector.delete("transaction", tid)

        if purchase_to_delete is not None:
            _delete_credit_purchase_cascade(db, purchase=purchase_to_delete, collector=collector)

        return collector

    if command == "recurringOccurrence.linkExisting":
        occ_id = _req_uuid(payload, "occurrenceId")
        source_type = _req_str(payload, "sourceType", max_len=32)
        source_id = _req_uuid(payload, "sourceId")
        if source_type not in ("TRANSACTION", "CREDIT_PURCHASE"):
            raise CommandValidationError("VALIDATION_ERROR", "sourceType deve ser TRANSACTION ou CREDIT_PURCHASE.")
        occ = db.get(RecurringOccurrenceRecord, occ_id)
        if occ is None:
            raise CommandValidationError("OCCURRENCE_NOT_FOUND", "Ocorrência não encontrada.")
        if occ.status != OccurrenceStatus.PLANNED.value:
            raise CommandSemanticConflictError(
                "OCCURRENCE_ALREADY_PROCESSED",
                "Ocorrência já processada.",
                entity_refs=[("recurring_occurrence", occ_id)],
            )
        if source_type == "TRANSACTION" and db.get(TransactionRecord, source_id) is None:
            raise CommandValidationError("SOURCE_NOT_FOUND", "Lançamento de origem não encontrado.")
        if source_type == "CREDIT_PURCHASE" and db.get(CreditPurchaseRecord, source_id) is None:
            raise CommandValidationError("SOURCE_NOT_FOUND", "Compra de origem não encontrada.")
        occ.status = OccurrenceStatus.REALIZED.value
        occ.realized_source_type = source_type
        occ.realized_source_id = source_id
        occ.updated_at = now
        db.flush()
        collector.upsert("recurring_occurrence", occ)
        return collector

    if command == "recurringOccurrence.update":
        occ_id = _req_uuid(payload, "occurrenceId")
        eff_dt = _req_date(payload, "effectiveDate")
        amt = _req_cents(payload, "plannedAmountCents", positive=True)
        status = OccurrenceStatus(payload["status"])
        if status == OccurrenceStatus.REALIZED:
            raise CommandValidationError("VALIDATION_ERROR", "Use recurringOccurrence.confirm para realizar ocorrência.")
        occ = db.get(RecurringOccurrenceRecord, occ_id)
        if occ is None:
            raise CommandValidationError("OCCURRENCE_NOT_FOUND", "Ocorrência não encontrada.")
        if occ.status == OccurrenceStatus.REALIZED.value:
            raise CommandSemanticConflictError(
                "OCCURRENCE_ALREADY_REALIZED",
                "Ocorrência já realizada não pode ter estado alterado aqui. Use a reversão de confirmação primeiro.",
                entity_refs=[("recurring_occurrence", occ_id)],
            )
        occ.effective_date = eff_dt
        occ.planned_amount_cents = amt
        occ.status = status.value
        if "overrideDescription" in payload:
            occ.override_description = _opt_str(payload, "overrideDescription", max_len=255)
        if "overrideNote" in payload:
            occ.override_note = _opt_str(payload, "overrideNote")
        occ.updated_at = now
        db.flush()
        collector.upsert("recurring_occurrence", occ)
        return collector

    # ==================== BUDGETS ====================
    if command == "budget.upsert":
        budget_id = _req_uuid(payload, "id")
        cat_id = _req_uuid(payload, "categoryId")
        ym = _req_ym(payload, "yearMonth")
        limit_cents = _req_cents(payload, "limitCents", positive=True)
        warn_pct = int(payload.get("warningThresholdPercent", 80))
        exc_pct = int(payload.get("exceededThresholdPercent", 100))
        repeat = bool(payload.get("repeatFollowingMonths", True))
        if not (1 <= warn_pct <= 100 and warn_pct <= exc_pct <= 200):
            raise CommandValidationError("VALIDATION_ERROR", "Limiares de alerta inválidos.")
        cat = db.get(CategoryRecord, cat_id)
        if cat is None or cat.type != CategoryType.EXPENSE.value:
            raise CommandValidationError("CATEGORY_INVALID", "Orçamentos são permitidos apenas para categorias de despesa.")
        existing = db.scalar(
            select(BudgetRecord).where(BudgetRecord.category_id == cat_id, BudgetRecord.year_month == str(ym))
        )
        if existing is not None:
            existing.limit_cents = limit_cents
            existing.warning_threshold_percent = warn_pct
            existing.exceeded_threshold_percent = exc_pct
            existing.repeat_following_months = repeat
            existing.updated_at = now
            db.flush()
            collector.upsert("budget", existing)
        else:
            rec = BudgetRecord(
                id=budget_id,
                category_id=cat_id,
                year_month=str(ym),
                limit_cents=limit_cents,
                warning_threshold_percent=warn_pct,
                exceeded_threshold_percent=exc_pct,
                repeat_following_months=repeat,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("budget", rec)
        return collector

    if command == "budget.delete":
        budget_id = _req_uuid(payload, "id")
        rec = db.get(BudgetRecord, budget_id)
        if rec is None:
            raise CommandValidationError("BUDGET_NOT_FOUND", "Orçamento não encontrado.")
        db.delete(rec)
        db.flush()
        collector.delete("budget", budget_id)
        return collector

    # ==================== GOALS & RESERVATIONS ====================
    if command in ("goal.create", "goal.update"):
        goal_id = _req_uuid(payload, "id")
        name = _req_str(payload, "name", max_len=120)
        target = _req_cents(payload, "targetCents", positive=True)
        deadline = _opt_date(payload, "deadline")
        color_hex = int(payload["colorHex"])
        icon_name = _req_str(payload, "iconName", max_len=64)
        state = GoalState(payload.get("state", GoalState.ACTIVE.value))
        note = _opt_str(payload, "note")
        if command == "goal.create":
            if db.get(GoalRecord, goal_id) is not None:
                raise CommandValidationError("DUPLICATE_ID", "Meta já existe.")
            rec = GoalRecord(
                id=goal_id,
                name=name,
                target_cents=target,
                deadline=deadline,
                color_hex=color_hex,
                icon_name=icon_name,
                state=state.value,
                note=note,
                created_at=now,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("goal", rec)
        else:
            rec = db.get(GoalRecord, goal_id)
            if rec is None:
                raise CommandValidationError("GOAL_NOT_FOUND", "Meta não encontrada.")
            rec.name = name
            rec.target_cents = target
            rec.deadline = deadline
            rec.color_hex = color_hex
            rec.icon_name = icon_name
            rec.state = state.value
            rec.note = note
            rec.updated_at = now
            db.flush()
            collector.upsert("goal", rec)
        return collector

    if command == "goal.reserve":
        ev_id = _req_uuid(payload, "eventId")
        goal_id = _req_uuid(payload, "goalId")
        acc_id = _req_uuid(payload, "accountId")
        amount = _req_cents(payload, "amountCents", positive=True)
        ev_date = _req_date(payload, "date")
        if ev_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da reserva não pode ser futura.")
        if db.get(GoalReservationEventRecord, ev_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Evento de reserva já existe.")
        snap = load_consistent_snapshot(db)
        goal = next((g for g in snap.goals if g.id == goal_id), None)
        if goal is None:
            raise CommandValidationError("GOAL_NOT_FOUND", "Meta não encontrada.")
        if goal.state == GoalState.ARCHIVED:
            raise CommandValidationError("GOAL_ARCHIVED", "Meta arquivada não aceita novas reservas.")
        acc_sum = next(
            (s for s in AccountBalanceEngine.compute_consolidated(snap, today).account_summaries if s.account.id == acc_id),
            None,
        )
        if acc_sum is None:
            raise CommandValidationError("ACCOUNT_NOT_FOUND", "Conta não encontrada.")
        if acc_sum.account.archived:
            raise CommandValidationError("ACCOUNT_ARCHIVED", "Conta arquivada não permite novas reservas.")
        if acc_sum.free_balance_cents <= 0 or amount > acc_sum.free_balance_cents:
            raise CommandSemanticConflictError(
                "INSUFFICIENT_FREE_BALANCE",
                f"Saldo livre insuficiente nesta conta ({format_brl(acc_sum.free_balance_cents)} disponível).",
                entity_refs=[("account", acc_id), ("goal", goal_id)],
            )
        rec = GoalReservationEventRecord(
            id=ev_id,
            goal_id=goal_id,
            account_id=acc_id,
            signed_amount_cents=amount,
            date=ev_date,
            note=_opt_str(payload, "note"),
            linked_transfer_id=None,
            created_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("goal_reservation_event", rec)
        return collector

    if command == "goal.release":
        ev_id = _req_uuid(payload, "eventId")
        goal_id = _req_uuid(payload, "goalId")
        acc_id = _req_uuid(payload, "accountId")
        amount = _req_cents(payload, "amountCents", positive=True)
        ev_date = _req_date(payload, "date")
        if ev_date > today:
            raise CommandValidationError("FUTURE_DATE_NOT_ALLOWED", "A data da liberação não pode ser futura.")
        if db.get(GoalReservationEventRecord, ev_id) is not None:
            raise CommandValidationError("DUPLICATE_ID", "Evento de liberação já existe.")
        snap = load_consistent_snapshot(db)
        reserved = sum(
            e.signed_amount_cents
            for e in snap.goal_reservation_events
            if e.goal_id == goal_id and e.account_id == acc_id
        )
        if amount > reserved:
            raise CommandSemanticConflictError(
                "RELEASE_EXCEEDS_RESERVED",
                f"Valor excede o total reservado nesta conta para esta meta ({format_brl(reserved)}).",
                entity_refs=[("account", acc_id), ("goal", goal_id)],
            )
        rec = GoalReservationEventRecord(
            id=ev_id,
            goal_id=goal_id,
            account_id=acc_id,
            signed_amount_cents=-amount,
            date=ev_date,
            note=_opt_str(payload, "note"),
            linked_transfer_id=None,
            created_at=now,
        )
        db.add(rec)
        db.flush()
        collector.upsert("goal_reservation_event", rec)
        return collector

    # ==================== REMINDER PREFERENCES ====================
    if command == "reminderPreference.upsert":
        pref_id = _req_str(payload, "id", max_len=36)
        rem_type = ReminderType(payload["type"])
        enabled = bool(payload["enabled"])
        days_before = max(0, min(60, int(payload["daysBefore"])))
        hour = max(0, min(23, int(payload["preferredHour"])))
        minute = max(0, min(59, int(payload["preferredMinute"])))
        existing = db.scalar(select(ReminderPreferenceRecord).where(ReminderPreferenceRecord.type == rem_type.value))
        if existing is not None:
            existing.enabled = enabled
            existing.days_before = days_before
            existing.preferred_hour = hour
            existing.preferred_minute = minute
            existing.updated_at = now
            db.flush()
            collector.upsert("reminder_preference", existing)
        else:
            rec = ReminderPreferenceRecord(
                id=pref_id,
                type=rem_type.value,
                enabled=enabled,
                days_before=days_before,
                preferred_hour=hour,
                preferred_minute=minute,
                updated_at=now,
            )
            db.add(rec)
            db.flush()
            collector.upsert("reminder_preference", rec)
        return collector

    raise CommandValidationError("UNKNOWN_COMMAND", f"Comando não suportado: {command}")

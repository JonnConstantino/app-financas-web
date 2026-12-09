from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.domain.dates import YearMonth, format_date_br
from app.domain.enums import OccurrenceStatus, ReminderType
from app.domain.finance.credit_card_engine import CreditCardEngine
from app.domain.finance.loan_engine import LoanEngine
from app.domain.finance.models import FinanceSnapshot
from app.domain.finance.planning_engine import BudgetAlertLevel, PlanningEngine
from app.domain.money import format_brl, format_percent


@dataclass(frozen=True)
class ReminderAlertCandidate:
    dedup_key: str
    type: ReminderType
    reference_id: str
    target_date: date
    title: str
    public_body: str
    sensitive_body: str


class ReminderEvaluator:
    """Exact port of Kotlin ReminderEvaluator generating deterministic deduplication keys."""

    @staticmethod
    def evaluate(
        snapshot: FinanceSnapshot,
        as_of_date: date,
        last_manual_backup_timestamp_ms: int | None = None,
        backup_reminder_days: int = 14,
        timezone_name: str = "America/Sao_Paulo",
    ) -> list[ReminderAlertCandidate]:
        prefs_by_type = {p.type: p for p in snapshot.reminder_preferences}
        candidates: list[ReminderAlertCandidate] = []
        tz = ZoneInfo(timezone_name)

        # 1. Invoice due
        inv_pref = prefs_by_type.get(ReminderType.INVOICE_DUE)
        if inv_pref is None or inv_pref.enabled:
            days_before = inv_pref.days_before if inv_pref else 3
            limit_date = as_of_date + timedelta(days=days_before)
            for inv in CreditCardEngine.build_invoice_summaries(snapshot, as_of_date):
                if inv.remaining_cents <= 0 or inv.invoice.due_date > limit_date:
                    continue
                overdue = as_of_date > inv.invoice.due_date
                tag = "OVERDUE" if overdue else "UPCOMING"
                key = f"INVOICE_DUE|{inv.invoice.id}|{inv.invoice.due_date.isoformat()}|{tag}"
                candidates.append(
                    ReminderAlertCandidate(
                        dedup_key=key,
                        type=ReminderType.INVOICE_DUE,
                        reference_id=inv.invoice.id,
                        target_date=inv.invoice.due_date,
                        title="Fatura vencida" if overdue else "Fatura próxima do vencimento",
                        public_body="Você possui uma fatura de cartão pendente.",
                        sensitive_body=(
                            f"Fatura {inv.card.name} ({format_date_br(inv.invoice.due_date)}): "
                            f"{format_brl(inv.remaining_cents)} em aberto."
                        ),
                    )
                )

        # 2. Loan due
        loan_pref = prefs_by_type.get(ReminderType.LOAN_DUE)
        if loan_pref is None or loan_pref.enabled:
            days_before = loan_pref.days_before if loan_pref else 3
            limit_date = as_of_date + timedelta(days=days_before)
            for loan in LoanEngine.build_loan_summaries(snapshot, as_of_date):
                for inst in loan.installments:
                    if inst.remaining_cents <= 0 or inst.installment.due_date > limit_date:
                        continue
                    overdue = as_of_date > inst.installment.due_date
                    tag = "OVERDUE" if overdue else "UPCOMING"
                    key = f"LOAN_DUE|{inst.installment.id}|{inst.installment.due_date.isoformat()}|{tag}"
                    candidates.append(
                        ReminderAlertCandidate(
                            dedup_key=key,
                            type=ReminderType.LOAN_DUE,
                            reference_id=inst.installment.id,
                            target_date=inst.installment.due_date,
                            title="Parcela de empréstimo vencida" if overdue else "Parcela de empréstimo próxima",
                            public_body="Há uma parcela de empréstimo aguardando pagamento.",
                            sensitive_body=(
                                f"{loan.loan.name} ({inst.installment.sequence}/{loan.loan.installment_count}) "
                                f"vence em {format_date_br(inst.installment.due_date)}: "
                                f"{format_brl(inst.remaining_cents)}."
                            ),
                        )
                    )

        # 3. Recurring due
        rec_pref = prefs_by_type.get(ReminderType.RECURRING_DUE)
        if rec_pref is None or rec_pref.enabled:
            days_before = rec_pref.days_before if rec_pref else 1
            limit_date = as_of_date + timedelta(days=days_before)
            rules_by_id = {r.id: r for r in snapshot.recurring_rules}
            for occ in snapshot.recurring_occurrences:
                if occ.status != OccurrenceStatus.PLANNED or occ.effective_date > limit_date:
                    continue
                rule = rules_by_id.get(occ.rule_id)
                if rule is None or not rule.active:
                    continue
                key = f"RECURRING_DUE|{occ.id}|{occ.effective_date.isoformat()}"
                desc = occ.override_description or rule.description
                candidates.append(
                    ReminderAlertCandidate(
                        dedup_key=key,
                        type=ReminderType.RECURRING_DUE,
                        reference_id=occ.id,
                        target_date=occ.effective_date,
                        title="Lançamento recorrente previsto",
                        public_body="Você tem um lançamento recorrente aguardando confirmação.",
                        sensitive_body=(
                            f"{desc} em {format_date_br(occ.effective_date)}: "
                            f"{format_brl(occ.planned_amount_cents)}."
                        ),
                    )
                )

        # 4. Budget alerts
        budget_pref = prefs_by_type.get(ReminderType.BUDGET_ALERT)
        if budget_pref is None or budget_pref.enabled:
            current_ym = YearMonth.from_date(as_of_date)
            for b in PlanningEngine.compute_monthly_budgets(snapshot, current_ym, as_of_date):
                if b.alert_level == BudgetAlertLevel.OK:
                    continue
                key = f"BUDGET_ALERT|{b.category.id}|{current_ym}|{b.alert_level.value}"
                candidates.append(
                    ReminderAlertCandidate(
                        dedup_key=key,
                        type=ReminderType.BUDGET_ALERT,
                        reference_id=b.budget.id,
                        target_date=as_of_date,
                        title="Orçamento ultrapassado" if b.alert_level == BudgetAlertLevel.EXCEEDED else "Alerta de orçamento",
                        public_body="Uma categoria atingiu o limite configurado do orçamento mensal.",
                        sensitive_body=(
                            f"{b.category.name}: {format_brl(b.total_consumed_cents)} de "
                            f"{format_brl(b.limit_cents)} ({format_percent(b.usage_percent)})."
                        ),
                    )
                )

        # 5. Backup reminder
        backup_pref = prefs_by_type.get(ReminderType.BACKUP_REMINDER)
        if backup_pref is None or backup_pref.enabled:
            interval_days = (backup_pref.days_before if (backup_pref and backup_pref.days_before > 0) else backup_reminder_days)
            if last_manual_backup_timestamp_ms is None:
                should_remind = bool(snapshot.transactions or snapshot.credit_purchases)
            else:
                last_date = datetime.fromtimestamp(last_manual_backup_timestamp_ms / 1000.0, tz=timezone.utc).astimezone(tz).date()
                should_remind = (as_of_date - last_date).days >= interval_days
            if should_remind:
                key = f"BACKUP_REMINDER|manual|{YearMonth.from_date(as_of_date)}|{as_of_date.day // 7}"
                candidates.append(
                    ReminderAlertCandidate(
                        dedup_key=key,
                        type=ReminderType.BACKUP_REMINDER,
                        reference_id="manual_backup",
                        target_date=as_of_date,
                        title="Lembrete de backup",
                        public_body="Faça uma cópia de segurança dos seus dados financeiros.",
                        sensitive_body="Recomendamos exportar um backup protegido por senha para manter seus dados seguros.",
                    )
                )

        return candidates

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.domain.enums import CashFlowDirection
from app.domain.finance.models import Account, FinanceSnapshot


@dataclass(frozen=True)
class AccountBalanceSummary:
    account: Account
    current_balance_cents: int
    reserved_cents: int
    free_balance_cents: int

    @property
    def has_negative_free_balance_warning(self) -> bool:
        return self.reserved_cents > 0 and self.free_balance_cents < 0


@dataclass(frozen=True)
class ConsolidatedBalanceSummary:
    total_balance_cents: int
    total_reserved_cents: int
    total_free_balance_cents: int
    account_summaries: list[AccountBalanceSummary]

    @property
    def accounts_with_negative_free_balance(self) -> list[AccountBalanceSummary]:
        return [s for s in self.account_summaries if s.has_negative_free_balance_warning]


class AccountBalanceEngine:
    """Exact port of Kotlin AccountBalanceEngine (post-REVIEW_REPORT.md)."""

    @staticmethod
    def compute_account_balance(
        account: Account,
        snapshot: FinanceSnapshot,
        as_of_date: date,
    ) -> int:
        if as_of_date < account.opening_date:
            return 0
        balance = account.opening_balance_cents
        for tx in snapshot.transactions:
            if tx.account_id != account.id:
                continue
            if tx.date > as_of_date:
                continue
            if tx.date < account.opening_date:
                continue
            if tx.direction == CashFlowDirection.IN:
                balance += tx.amount_cents
            else:
                balance -= tx.amount_cents
        return balance

    @staticmethod
    def compute_reserved_for_account(
        account_id: str,
        snapshot: FinanceSnapshot,
        as_of_date: date | None = None,
    ) -> int:
        account = next((a for a in snapshot.accounts if a.id == account_id), None)
        if as_of_date is not None and account is not None and as_of_date < account.opening_date:
            return 0
        total = 0
        for ev in snapshot.goal_reservation_events:
            if ev.account_id != account_id:
                continue
            if as_of_date is not None and ev.date > as_of_date:
                continue
            if account is not None and ev.date < account.opening_date:
                continue
            total += ev.signed_amount_cents
        return max(0, total)

    @staticmethod
    def compute_consolidated(
        snapshot: FinanceSnapshot,
        as_of_date: date,
        include_archived: bool = True,
    ) -> ConsolidatedBalanceSummary:
        target_accounts = (
            list(snapshot.accounts)
            if include_archived
            else [a for a in snapshot.accounts if not a.archived]
        )
        summaries: list[AccountBalanceSummary] = []
        for account in target_accounts:
            if as_of_date < account.opening_date:
                summaries.append(
                    AccountBalanceSummary(
                        account=account,
                        current_balance_cents=0,
                        reserved_cents=0,
                        free_balance_cents=0,
                    )
                )
            else:
                current = AccountBalanceEngine.compute_account_balance(account, snapshot, as_of_date)
                reserved = AccountBalanceEngine.compute_reserved_for_account(account.id, snapshot, as_of_date)
                summaries.append(
                    AccountBalanceSummary(
                        account=account,
                        current_balance_cents=current,
                        reserved_cents=reserved,
                        free_balance_cents=current - reserved,
                    )
                )
        total_balance = sum(s.current_balance_cents for s in summaries)
        total_reserved = sum(s.reserved_cents for s in summaries)
        return ConsolidatedBalanceSummary(
            total_balance_cents=total_balance,
            total_reserved_cents=total_reserved,
            total_free_balance_cents=total_balance - total_reserved,
            account_summaries=summaries,
        )

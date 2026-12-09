from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.domain.enums import PeriodPreset

_YEAR_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


@dataclass(frozen=True, order=True)
class YearMonth:
    year: int
    month: int

    def __post_init__(self) -> None:
        if not (1 <= self.month <= 12):
            raise ValueError("Mês inválido.")

    @classmethod
    def parse(cls, value: str) -> "YearMonth":
        match = _YEAR_MONTH_RE.match(value)
        if not match:
            raise ValueError(f"Competência inválida (esperado YYYY-MM): {value}")
        return cls(year=int(match.group(1)), month=int(match.group(2)))

    @classmethod
    def from_date(cls, d: date) -> "YearMonth":
        return cls(year=d.year, month=d.month)

    def length_of_month(self) -> int:
        return calendar.monthrange(self.year, self.month)[1]

    def at_day(self, day: int) -> date:
        return date(self.year, self.month, day)

    def at_end_of_month(self) -> date:
        return date(self.year, self.month, self.length_of_month())

    def plus_months(self, months: int) -> "YearMonth":
        total = (self.year * 12 + (self.month - 1)) + months
        new_year, zero_month = divmod(total, 12)
        return YearMonth(year=new_year, month=zero_month + 1)

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


@dataclass(frozen=True)
class DateRange:
    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("Data final não pode ser anterior à data inicial.")

    def contains(self, d: date) -> bool:
        return self.start <= d <= self.end

    def day_count_inclusive(self) -> int:
        return (self.end - self.start).days + 1


def clamp_day_of_month(ym: YearMonth, configured_day: int) -> date:
    """Exact parity with Android DateUtils.clampDayOfMonth."""
    safe_day = max(1, min(configured_day, ym.length_of_month()))
    return ym.at_day(safe_day)


def compute_cycle_window(cycle: YearMonth, closing_day: int, due_day: int) -> tuple[date, date]:
    """Exact parity with Android CreditCardEngine.computeCycleWindow."""
    closing_date = clamp_day_of_month(cycle, closing_day)
    due_month = cycle if due_day > closing_day else cycle.plus_months(1)
    due_date = clamp_day_of_month(due_month, due_day)
    return closing_date, due_date


def determine_default_first_cycle(purchase_date: date, closing_day: int, due_day: int) -> YearMonth:
    """Exact parity with Android CreditCardEngine.determineDefaultFirstCycle."""
    same_month_cycle = YearMonth.from_date(purchase_date)
    same_month_closing = clamp_day_of_month(same_month_cycle, closing_day)
    if purchase_date >= same_month_closing:
        return same_month_cycle.plus_months(1)
    return same_month_cycle


def resolve_period(
    preset: PeriodPreset,
    today: date,
    last_n_days: int = 7,
    custom_start: date | None = None,
    custom_end: date | None = None,
    earliest_date: date = date(2000, 1, 1),
) -> DateRange:
    """Exact parity with Android DateUtils.resolvePeriod."""
    if preset == PeriodPreset.TODAY:
        return DateRange(today, today)
    if preset == PeriodPreset.YESTERDAY:
        y = today - timedelta(days=1)
        return DateRange(y, y)
    if preset == PeriodPreset.THIS_WEEK:
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        return DateRange(monday, sunday)
    if preset == PeriodPreset.LAST_7_DAYS:
        return DateRange(today - timedelta(days=6), today)
    if preset == PeriodPreset.THIS_MONTH:
        ym = YearMonth.from_date(today)
        return DateRange(ym.at_day(1), ym.at_end_of_month())
    if preset == PeriodPreset.PREVIOUS_MONTH:
        ym = YearMonth.from_date(today).plus_months(-1)
        return DateRange(ym.at_day(1), ym.at_end_of_month())
    if preset == PeriodPreset.LAST_30_DAYS:
        return DateRange(today - timedelta(days=29), today)
    if preset == PeriodPreset.THIS_SEMESTER:
        if today.month <= 6:
            return DateRange(date(today.year, 1, 1), date(today.year, 6, 30))
        return DateRange(date(today.year, 7, 1), date(today.year, 12, 31))
    if preset == PeriodPreset.THIS_YEAR:
        return DateRange(date(today.year, 1, 1), date(today.year, 12, 31))
    if preset == PeriodPreset.ALL_TIME:
        start = today if earliest_date > today else earliest_date
        end = date(today.year + 10, today.month, min(today.day, calendar.monthrange(today.year + 10, today.month)[1]))
        return DateRange(start, end)
    if preset == PeriodPreset.LAST_N_DAYS:
        n = max(1, last_n_days)
        return DateRange(today - timedelta(days=n - 1), today)
    # CUSTOM
    start = custom_start or today.replace(day=1)
    end = custom_end or today
    return DateRange(end, start) if end < start else DateRange(start, end)


_MONTH_NAMES_SHORT = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")


def format_date_br(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}/{d.year:04d}"


def format_year_month_short(ym: YearMonth) -> str:
    return f"{_MONTH_NAMES_SHORT[ym.month - 1]}/{ym.year:04d}"


def previous_equivalent_range(preset: PeriodPreset, current: DateRange) -> DateRange | None:
    if preset == PeriodPreset.ALL_TIME:
        return None
    if preset in (PeriodPreset.THIS_MONTH, PeriodPreset.PREVIOUS_MONTH):
        prev_ym = YearMonth.from_date(current.start).plus_months(-1)
        return DateRange(prev_ym.at_day(1), prev_ym.at_end_of_month())
    if preset == PeriodPreset.THIS_YEAR:
        prev_year = current.start.year - 1
        return DateRange(date(prev_year, 1, 1), date(prev_year, 12, 31))
    if preset == PeriodPreset.THIS_SEMESTER:
        if current.start.month <= 6:
            return DateRange(date(current.start.year - 1, 7, 1), date(current.start.year - 1, 12, 31))
        return DateRange(date(current.start.year, 1, 1), date(current.start.year, 6, 30))
    days = current.day_count_inclusive()
    prev_end = current.start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return DateRange(prev_start, prev_end)

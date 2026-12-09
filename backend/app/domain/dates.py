from __future__ import annotations

import calendar
from functools import lru_cache
import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.domain.enums import BusinessDayAdjustment, HolidayCalendar, PeriodPreset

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


def easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday (Meeus/Jones/Butcher integer algorithm, exact for all Gregorian years)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


@lru_cache(maxsize=256)
def brazilian_holidays_for_year(
    year: int,
    calendar_kind: HolidayCalendar = HolidayCalendar.BR_NATIONAL,
) -> frozenset[date]:
    """
    Deterministic Brazilian holiday set for `year`:
    - NONE: empty set (only weekends are non-business days).
    - BR_NATIONAL: Federal national holidays (Lei 662/1949, Lei 6.802/1980, Lei 14.759/2023)
      including Good Friday (Sexta-feira Santa) and Consciência Negra (from 2024 onward).
    - BR_BANKING: BR_NATIONAL + FEBRABAN bank holidays (Carnaval Mon/Tue + Corpus Christi).
    """
    if calendar_kind == HolidayCalendar.NONE:
        return frozenset()

    easter = easter_sunday(year)
    holidays: set[date] = {
        date(year, 1, 1),   # Confraternização Universal
        date(year, 4, 21),  # Tiradentes
        date(year, 5, 1),   # Dia do Trabalho
        date(year, 9, 7),   # Independência do Brasil
        date(year, 10, 12), # Nossa Senhora Aparecida
        date(year, 11, 2),  # Finados
        date(year, 11, 15), # Proclamação da República
        date(year, 12, 25), # Natal
        easter - timedelta(days=2),  # Sexta-feira Santa (Paixão de Cristo)
    }
    if year >= 2024:
        holidays.add(date(year, 11, 20))  # Dia Nacional de Zumbi e da Consciência Negra

    if calendar_kind == HolidayCalendar.BR_BANKING:
        holidays.add(easter - timedelta(days=48))  # Carnaval (segunda)
        holidays.add(easter - timedelta(days=47))  # Carnaval (terça)
        holidays.add(easter + timedelta(days=60))  # Corpus Christi

    return frozenset(holidays)


def is_business_day(d: date, calendar_kind: HolidayCalendar = HolidayCalendar.BR_NATIONAL) -> bool:
    if d.weekday() >= 5:  # Saturday (5) or Sunday (6)
        return False
    return d not in brazilian_holidays_for_year(d.year, calendar_kind)


def adjust_business_day(
    d: date,
    adjustment: BusinessDayAdjustment,
    calendar_kind: HolidayCalendar = HolidayCalendar.BR_NATIONAL,
) -> date:
    if adjustment == BusinessDayAdjustment.NONE:
        return d
    step = 1 if adjustment == BusinessDayAdjustment.NEXT_BUSINESS_DAY else -1
    cur = d
    while not is_business_day(cur, calendar_kind):
        cur += timedelta(days=step)
    return cur


def nth_business_day_of_month(
    ym: YearMonth,
    n: int,
    calendar_kind: HolidayCalendar = HolidayCalendar.BR_NATIONAL,
) -> date:
    """Returns the n-th business day (1-indexed) of `ym`, clamped to the last business day of the month."""
    safe_n = max(1, n)
    business_days: list[date] = []
    for day_num in range(1, ym.length_of_month() + 1):
        candidate = ym.at_day(day_num)
        if is_business_day(candidate, calendar_kind):
            business_days.append(candidate)
            if len(business_days) == safe_n:
                return candidate
    if not business_days:
        return ym.at_end_of_month()
    return business_days[-1]


def last_business_day_of_month(
    ym: YearMonth,
    calendar_kind: HolidayCalendar = HolidayCalendar.BR_NATIONAL,
) -> date:
    """Returns the last business day of `ym`."""
    for day_num in range(ym.length_of_month(), 0, -1):
        candidate = ym.at_day(day_num)
        if is_business_day(candidate, calendar_kind):
            return candidate
    return ym.at_end_of_month()


def rolling_horizon_end(today: date, horizon_months: int = 12) -> date:
    """Computes the inclusive end date for a rolling planning horizon of `horizon_months` future months."""
    safe_months = max(1, min(horizon_months, 36))
    return YearMonth.from_date(today).plus_months(safe_months).at_end_of_month()

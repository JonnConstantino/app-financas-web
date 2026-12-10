from __future__ import annotations

from datetime import date

import pytest

from app.domain.dates import (
    DateRange,
    YearMonth,
    clamp_day_of_month,
    compute_cycle_window,
    determine_default_first_cycle,
    previous_equivalent_range,
    resolve_period,
)
from app.domain.enums import PeriodPreset
from app.domain.money import (
    MAX_CENTS,
    format_cents_as_plain_decimal,
    is_within_monetary_bounds,
    parse_cents_string,
    split_installments,
)


def test_money_bounds_and_string_parsing_match_android() -> None:
    assert MAX_CENTS == 99_999_999_999
    assert is_within_monetary_bounds(0)
    assert is_within_monetary_bounds(MAX_CENTS)
    assert is_within_monetary_bounds(-MAX_CENTS)
    assert not is_within_monetary_bounds(MAX_CENTS + 1)
    assert not is_within_monetary_bounds(-MAX_CENTS - 1)

    assert parse_cents_string("1250") == 1250
    assert parse_cents_string("-5000") == -5000
    assert parse_cents_string("0") == 0

    with pytest.raises(ValueError):
        parse_cents_string("12.50")
    with pytest.raises(ValueError):
        parse_cents_string("0", require_positive=True)
    with pytest.raises(ValueError):
        parse_cents_string(str(MAX_CENTS + 1))


def test_split_installments_matches_android_exactly() -> None:
    assert split_installments(10_000, 3) == [3_334, 3_333, 3_333]
    for count in range(1, 25):
        parts = split_installments(123_457, count)
        assert len(parts) == count
        assert sum(parts) == 123_457
        assert max(parts) - min(parts) <= 1

    with pytest.raises(ValueError):
        split_installments(MAX_CENTS + 1, 2)


def test_format_cents_as_plain_decimal() -> None:
    assert format_cents_as_plain_decimal(0) == "0.00"
    assert format_cents_as_plain_decimal(123_456) == "1234.56"
    assert format_cents_as_plain_decimal(-9_905) == "-99.05"
    assert format_cents_as_plain_decimal(MAX_CENTS, ",") == "999999999,99"


def test_date_clamping_card_cycles_and_last_n_days_match_android() -> None:
    assert clamp_day_of_month(YearMonth(2026, 2), 31) == date(2026, 2, 28)
    assert clamp_day_of_month(YearMonth(2028, 2), 31) == date(2028, 2, 29)
    assert clamp_day_of_month(YearMonth(2026, 3), 31) == date(2026, 3, 31)

    assert compute_cycle_window(YearMonth(2026, 2), closing_day=31, due_day=10) == (
        date(2026, 2, 28),
        date(2026, 3, 10),
    )
    assert compute_cycle_window(YearMonth(2026, 3), closing_day=31, due_day=10) == (
        date(2026, 3, 31),
        date(2026, 4, 10),
    )
    assert determine_default_first_cycle(date(2026, 3, 31), closing_day=31, due_day=10) == YearMonth(2026, 4)

    r = resolve_period(PeriodPreset.LAST_N_DAYS, date(2026, 12, 8), last_n_days=3)
    assert r.start == date(2026, 12, 6)
    assert r.end == date(2026, 12, 8)
    assert r.day_count_inclusive() == 3


@pytest.mark.parametrize(
    ("today", "expected_start", "expected_end"),
    [
        (date(2026, 12, 1), date(2026, 11, 1), date(2026, 11, 30)),
        (date(2026, 12, 10), date(2026, 11, 1), date(2026, 11, 30)),
        (date(2026, 12, 31), date(2026, 11, 1), date(2026, 11, 30)),
        # Transição de janeiro para dezembro do ano anterior
        (date(2026, 1, 1), date(2025, 12, 1), date(2025, 12, 31)),
        (date(2026, 1, 15), date(2025, 12, 1), date(2025, 12, 31)),
        (date(2027, 1, 31), date(2026, 12, 1), date(2026, 12, 31)),
        # Fevereiro em ano não bissexto e anos bissextos
        (date(2026, 3, 1), date(2026, 2, 1), date(2026, 2, 28)),
        (date(2026, 3, 31), date(2026, 2, 1), date(2026, 2, 28)),
        (date(2024, 3, 31), date(2024, 2, 1), date(2024, 2, 29)),
        (date(2028, 3, 15), date(2028, 2, 1), date(2028, 2, 29)),
    ],
)
def test_resolve_period_previous_month_boundaries(
    today: date, expected_start: date, expected_end: date
) -> None:
    resolved = resolve_period(PeriodPreset.PREVIOUS_MONTH, today)
    assert resolved == DateRange(expected_start, expected_end)


def test_previous_equivalent_range_for_previous_month() -> None:
    # Nov/2026 -> Out/2026
    nov_2026 = resolve_period(PeriodPreset.PREVIOUS_MONTH, date(2026, 12, 10))
    assert previous_equivalent_range(PeriodPreset.PREVIOUS_MONTH, nov_2026) == DateRange(
        date(2026, 10, 1), date(2026, 10, 31)
    )

    # Jan/2026 (a partir de Fev/2026) -> Dez/2025
    jan_2026 = resolve_period(PeriodPreset.PREVIOUS_MONTH, date(2026, 2, 15))
    assert jan_2026 == DateRange(date(2026, 1, 1), date(2026, 1, 31))
    assert previous_equivalent_range(PeriodPreset.PREVIOUS_MONTH, jan_2026) == DateRange(
        date(2025, 12, 1), date(2025, 12, 31)
    )

    # Mar/2024 (a partir de Abr/2024) -> Fev/2024 (bissexto)
    mar_2024 = resolve_period(PeriodPreset.PREVIOUS_MONTH, date(2024, 4, 10))
    assert previous_equivalent_range(PeriodPreset.PREVIOUS_MONTH, mar_2024) == DateRange(
        date(2024, 2, 1), date(2024, 2, 29)
    )

    # Mar/2026 (a partir de Abr/2026) -> Fev/2026 (não bissexto)
    mar_2026 = resolve_period(PeriodPreset.PREVIOUS_MONTH, date(2026, 4, 10))
    assert previous_equivalent_range(PeriodPreset.PREVIOUS_MONTH, mar_2026) == DateRange(
        date(2026, 2, 1), date(2026, 2, 28)
    )


def test_resolve_period_all_remaining_presets() -> None:
    today = date(2026, 12, 10)  # Thursday

    assert resolve_period(PeriodPreset.TODAY, today) == DateRange(date(2026, 12, 10), date(2026, 12, 10))
    assert resolve_period(PeriodPreset.YESTERDAY, today) == DateRange(date(2026, 12, 9), date(2026, 12, 9))
    assert resolve_period(PeriodPreset.THIS_WEEK, today) == DateRange(date(2026, 12, 7), date(2026, 12, 13))
    assert resolve_period(PeriodPreset.LAST_7_DAYS, today) == DateRange(date(2026, 12, 4), date(2026, 12, 10))
    assert resolve_period(PeriodPreset.THIS_MONTH, today) == DateRange(date(2026, 12, 1), date(2026, 12, 31))
    assert resolve_period(PeriodPreset.LAST_30_DAYS, today) == DateRange(date(2026, 11, 11), date(2026, 12, 10))
    assert resolve_period(PeriodPreset.THIS_SEMESTER, date(2026, 5, 10)) == DateRange(
        date(2026, 1, 1), date(2026, 6, 30)
    )
    assert resolve_period(PeriodPreset.THIS_SEMESTER, today) == DateRange(date(2026, 7, 1), date(2026, 12, 31))
    assert resolve_period(PeriodPreset.THIS_YEAR, today) == DateRange(date(2026, 1, 1), date(2026, 12, 31))
    assert resolve_period(PeriodPreset.ALL_TIME, today) == DateRange(date(2000, 1, 1), date(2036, 12, 10))
    assert resolve_period(PeriodPreset.LAST_N_DAYS, today, last_n_days=30) == DateRange(
        date(2026, 11, 11), date(2026, 12, 10)
    )
    assert resolve_period(
        PeriodPreset.CUSTOM,
        today,
        custom_start=date(2026, 11, 5),
        custom_end=date(2026, 11, 20),
    ) == DateRange(date(2026, 11, 5), date(2026, 11, 20))

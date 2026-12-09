from __future__ import annotations

from datetime import date

import pytest

from app.domain.dates import (
    YearMonth,
    clamp_day_of_month,
    compute_cycle_window,
    determine_default_first_cycle,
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

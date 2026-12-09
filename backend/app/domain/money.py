from __future__ import annotations

import re

MAX_CENTS: int = 99_999_999_999  # R$ 999.999.999,99 (exact parity with Android MoneyFormatter.MAX_CENTS)
_SIGNED_INT_RE = re.compile(r"^-?(0|[1-9][0-9]{0,10})$")


def is_within_monetary_bounds(cents: int) -> bool:
    return -MAX_CENTS <= cents <= MAX_CENTS


def parse_cents_string(value: str, *, require_positive: bool = False) -> int:
    if not isinstance(value, str) or not _SIGNED_INT_RE.match(value):
        raise ValueError("Valor monetário deve ser string decimal inteira em centavos.")
    cents = int(value)
    if not is_within_monetary_bounds(cents):
        raise ValueError("Valor monetário fora dos limites suportados (MAX_CENTS).")
    if require_positive and cents <= 0:
        raise ValueError("Valor monetário deve ser estritamente positivo.")
    return cents


def format_cents_string(cents: int) -> str:
    if not is_within_monetary_bounds(cents):
        raise ValueError("Valor monetário fora dos limites suportados (MAX_CENTS).")
    return str(cents)


def format_cents_as_plain_decimal(cents: int, decimal_separator: str = ".") -> str:
    is_negative = cents < 0
    abs_cents = -cents if is_negative else cents
    reais, centavos = divmod(abs_cents, 100)
    sign = "-" if is_negative else ""
    return f"{sign}{reais}{decimal_separator}{centavos:02d}"


def split_installments(total_cents: int, count: int) -> list[int]:
    """Deterministic installment split matching Android MoneyFormatter.splitInstallments."""
    if total_cents <= 0:
        raise ValueError("Valor total deve ser positivo.")
    if total_cents > MAX_CENTS:
        raise ValueError("Valor total excede o limite suportado.")
    if count < 1:
        raise ValueError("Número de parcelas deve ser pelo menos 1.")
    base, remainder = divmod(total_cents, count)
    return [base + 1 if idx < remainder else base for idx in range(count)]


def calculate_percentage(part_cents: int, total_cents: int) -> float:
    """Display-only percentage matching Android MoneyFormatter.calculatePercentage. Never divides by zero."""
    if total_cents == 0:
        return 0.0
    return (float(part_cents) / float(total_cents)) * 100.0


def format_brl(cents: int, *, show_plus_sign: bool = False, masked: bool = False) -> str:
    if masked:
        return "R$ •••••"
    is_negative = cents < 0
    abs_cents = -cents if is_negative else cents
    reais, centavos = divmod(abs_cents, 100)
    reais_str = f"{reais:,}".replace(",", ".")
    if is_negative:
        prefix = "-R$ "
    elif show_plus_sign and cents > 0:
        prefix = "+R$ "
    else:
        prefix = "R$ "
    return f"{prefix}{reais_str},{centavos:02d}"


def format_percent(percent: float) -> str:
    import math

    if not math.isfinite(percent):
        return "0,0%"
    rounded_tenths = int(math.floor(percent * 10.0 + 0.5)) if percent >= 0 else -int(math.floor(-percent * 10.0 + 0.5))
    negative = rounded_tenths < 0
    abs_tenths = -rounded_tenths if negative else rounded_tenths
    whole, frac = divmod(abs_tenths, 10)
    sign = "-" if negative else ""
    return f"{sign}{whole},{frac}%"

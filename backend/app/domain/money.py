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


def validate_installment_amounts(
    total_cents: int,
    installment_count: int,
    amounts_cents: list[int],
) -> list[int]:
    """Validates an explicit installment distribution against total_cents, count, and integer bounds."""
    if installment_count < 1:
        raise ValueError("Número de parcelas deve ser pelo menos 1.")
    if total_cents <= 0 or total_cents > MAX_CENTS:
        raise ValueError("Valor total fora dos limites suportados.")
    if len(amounts_cents) != installment_count:
        raise ValueError(
            f"Quantidade de parcelas ({len(amounts_cents)}) deve ser igual a installmentCount ({installment_count})."
        )
    validated: list[int] = []
    for idx, amt in enumerate(amounts_cents):
        if isinstance(amt, bool) or not isinstance(amt, int):
            raise ValueError(f"Valor da parcela {idx + 1} deve ser inteiro em centavos.")
        if amt <= 0 or amt > MAX_CENTS:
            raise ValueError(f"Valor da parcela {idx + 1} fora dos limites suportados.")
        validated.append(amt)
    actual_sum = sum(validated)
    if actual_sum != total_cents:
        raise ValueError(
            f"A soma das parcelas ({actual_sum}) deve corresponder exatamente ao total ({total_cents})."
        )
    return validated


def redistribute_installments(
    total_cents: int,
    count: int,
    fixed_amounts_by_index: dict[int, int],
) -> list[int]:
    """
    Deterministically redistributes remaining balance across non-fixed installments.
    Remainder cents go to earliest non-fixed installments with no cent creation or loss.
    """
    if count < 1:
        raise ValueError("Número de parcelas deve ser pelo menos 1.")
    if total_cents <= 0 or total_cents > MAX_CENTS:
        raise ValueError("Valor total fora dos limites suportados.")

    fixed_clean: dict[int, int] = {}
    for idx, amt in fixed_amounts_by_index.items():
        if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx >= count:
            raise ValueError(f"Índice de parcela inválido: {idx}.")
        if isinstance(amt, bool) or not isinstance(amt, int) or amt <= 0 or amt > MAX_CENTS:
            raise ValueError(f"Valor fixado da parcela {idx + 1} inválido.")
        fixed_clean[idx] = amt

    free_indices = [i for i in range(count) if i not in fixed_clean]
    fixed_sum = sum(fixed_clean.values())
    if not free_indices:
        if fixed_sum != total_cents:
            raise ValueError("Todas as parcelas estão fixadas e a soma difere do total.")
        return [fixed_clean[i] for i in range(count)]

    remaining = total_cents - fixed_sum
    if remaining < len(free_indices):
        raise ValueError(
            "Saldo restante insuficiente para distribuir pelo menos R$ 0,01 às parcelas não fixadas."
        )

    free_amounts = split_installments(remaining, len(free_indices))
    result = [0] * count
    for idx, amt in fixed_clean.items():
        result[idx] = amt
    for free_idx, amt in zip(free_indices, free_amounts):
        result[free_idx] = amt
    return result


def is_custom_installment_distribution(total_cents: int, amounts_cents: list[int]) -> bool:
    """Returns True when persisted installment amounts differ from automatic split_installments."""
    if not amounts_cents:
        return False
    return amounts_cents != split_installments(total_cents, len(amounts_cents))


def distribute_proportional_cents(
    total_to_distribute_cents: int,
    weighted_items: list[tuple[str, int, int]],
) -> dict[str, int]:
    """
    Deterministically distributes an integer cent amount proportionally across weighted items
    using pure integer Hamilton (largest-remainder) arithmetic — zero floating point.

    Each item is (item_id, sequence, weight_cents) with weight_cents > 0.
    Invariants guaranteed:
      - 0 <= allocated[item_id] <= weight_cents
      - sum(allocated.values()) == total_to_distribute_cents
    Tie-breaker for equal remainders: highest sequence first (furthest installment first),
    then lexicographical item_id ascending.
    """
    if isinstance(total_to_distribute_cents, bool) or not isinstance(total_to_distribute_cents, int):
        raise ValueError("Valor a distribuir deve ser inteiro em centavos.")
    if not weighted_items:
        if total_to_distribute_cents != 0:
            raise ValueError("Lista de parcelas vazia para distribuição monetária.")
        return {}
    total_weight = 0
    seen_ids: set[str] = set()
    for item_id, _seq, weight in weighted_items:
        if item_id in seen_ids:
            raise ValueError(f"Item duplicado na distribuição: {item_id}")
        seen_ids.add(item_id)
        if isinstance(weight, bool) or not isinstance(weight, int) or weight <= 0:
            raise ValueError(f"Peso inválido para item {item_id}.")
        total_weight += weight
    if total_to_distribute_cents < 0 or total_to_distribute_cents > total_weight:
        raise ValueError("Valor a distribuir deve estar entre 0 e a soma dos valores selecionados.")
    if total_to_distribute_cents == 0:
        return {item_id: 0 for item_id, _seq, _w in weighted_items}

    # Sort canonically before computing base + remainder
    ordered = sorted(weighted_items, key=lambda x: (x[1], x[0]))
    bases: dict[str, int] = {}
    remainders: list[tuple[int, int, str, int]] = []  # (rem, seq, item_id, weight)
    allocated_sum = 0
    for item_id, seq, weight in ordered:
        num = total_to_distribute_cents * weight
        base, rem = divmod(num, total_weight)
        bases[item_id] = base
        allocated_sum += base
        remainders.append((rem, seq, item_id, weight))

    leftover = total_to_distribute_cents - allocated_sum
    if leftover > 0:
        # Largest remainder first; deterministic tie-breaker: highest sequence first, then item_id ASC
        remainders.sort(key=lambda r: (-r[0], -r[1], r[2]))
        for _rem, _seq, item_id, weight in remainders:
            if leftover <= 0:
                break
            if bases[item_id] < weight:
                bases[item_id] += 1
                leftover -= 1

    assert leftover == 0
    return bases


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

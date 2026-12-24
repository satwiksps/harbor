"""Exact amounts in a store's own currency."""

from decimal import ROUND_FLOOR, Decimal, InvalidOperation

from reeve.stores.toolbox import StoreError

LARGEST = Decimal(1_000_000_000)


def read_amount(value: str, decimals: int, *, allow_zero: bool = False) -> Decimal:
    """Read an amount someone asked for. Never round it: a changed amount is a wrong one."""
    try:
        amount = Decimal(value.strip())
    except InvalidOperation:
        raise StoreError("Write amounts as plain numbers, for example 499.00") from None
    if not amount.is_finite() or amount < 0 or amount > LARGEST:
        raise StoreError("The amount is out of range")
    if amount == 0 and not allow_zero:
        raise StoreError("The amount must be more than zero")
    if amount != amount.quantize(Decimal(1).scaleb(-decimals)):
        places = "no decimal places" if decimals == 0 else f"at most {decimals} decimal places"
        raise StoreError(f"This store's currency uses {places}")
    return amount


def store_amount(value) -> Decimal:
    """Read an amount the store sent. Empty means none."""
    try:
        amount = Decimal(str(value or "0"))
    except InvalidOperation:
        amount = Decimal("NaN")
    if not amount.is_finite():
        raise StoreError("The store returned an invalid amount")
    return amount


def show(amount: Decimal, decimals: int) -> str:
    return format(amount, f".{decimals}f")


def percent_change(before: Decimal, after: Decimal) -> Decimal:
    """How big a change is, up or down. Starting from nothing counts as 100 percent."""
    if before == after:
        return Decimal(0)
    if before == 0:
        return Decimal(100)
    return (abs(after - before) / abs(before) * 100).quantize(Decimal("0.01"))


def divide(amount: Decimal, weights: list[Decimal], decimals: int) -> list[Decimal]:
    """Split an amount in proportion to weights, so that the parts add up exactly."""
    total, unit = sum(weights), Decimal(1).scaleb(-decimals)
    if total <= 0:
        raise ValueError("Weights must add up to more than zero")
    exact = [amount * weight / total for weight in weights]
    parts = [value.quantize(unit, ROUND_FLOOR) for value in exact]
    # Give the units lost to rounding to the parts that lost the most.
    missing = int((amount - sum(parts)) / unit)
    for index in sorted(range(len(parts)), key=lambda i: parts[i] - exact[i])[:missing]:
        parts[index] += unit
    return parts

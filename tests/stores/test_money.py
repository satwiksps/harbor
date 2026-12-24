from decimal import Decimal

import pytest

from reeve.stores.money import divide, read_amount, show, store_amount
from reeve.stores.toolbox import StoreError


@pytest.mark.parametrize(
    ("text", "decimals", "shown"),
    [("499", 2, "499.00"), (" 0.10 ", 2, "0.10"), ("1500", 0, "1500"), ("1.234", 3, "1.234")],
)
def test_amounts_follow_the_currency(text, decimals, shown):
    assert show(read_amount(text, decimals), decimals) == shown


@pytest.mark.parametrize(
    ("text", "decimals"),
    [
        ("1.001", 2),
        ("0.5", 0),
        ("-1", 2),
        ("0", 2),
        ("NaN", 2),
        ("Infinity", 2),
        ("1e30", 2),
        ("1,000", 2),
        ("ten", 2),
        ("", 2),
    ],
)
def test_amounts_are_refused_rather_than_rounded(text, decimals):
    with pytest.raises(StoreError):
        read_amount(text, decimals)


def test_zero_needs_to_be_expected():
    assert read_amount("0.00", 2, allow_zero=True) == 0


@pytest.mark.parametrize("value", ["NaN", "free", "Infinity"])
def test_a_store_cannot_send_an_impossible_amount(value):
    with pytest.raises(StoreError, match="invalid amount"):
        store_amount(value)


def test_missing_store_amounts_count_as_zero():
    assert store_amount("") == store_amount(None) == 0


@pytest.mark.parametrize(
    ("amount", "weights", "decimals", "parts"),
    [
        ("100", ["1", "1", "1"], 2, ["33.34", "33.33", "33.33"]),
        ("100", ["1", "1", "1"], 0, ["34", "33", "33"]),
        ("10.00", ["600", "60"], 2, ["9.09", "0.91"]),
        ("5.00", ["0", "3"], 2, ["0.00", "5.00"]),
        # A discount can be stored as a negative fee.
        ("90.00", ["100", "-10"], 2, ["100.00", "-10.00"]),
    ],
)
def test_parts_always_add_up(amount, weights, decimals, parts):
    result = divide(Decimal(amount), [Decimal(weight) for weight in weights], decimals)
    assert [show(part, decimals) for part in result] == parts
    assert sum(result) == Decimal(amount)

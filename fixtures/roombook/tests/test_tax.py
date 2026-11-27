from decimal import Decimal

import pytest

from roombook.tax import add_tax, round_cents, tax_on


def test_tax_is_twenty_percent():
    assert tax_on(Decimal("100")) == Decimal("20.00")


def test_tax_rounds_half_up():
    assert tax_on(Decimal("0.025")) == Decimal("0.01")


def test_tax_of_zero_is_zero():
    assert tax_on(Decimal("0")) == Decimal("0.00")


def test_add_tax_to_amount():
    assert add_tax(Decimal("170")) == Decimal("204.00")


@pytest.mark.parametrize(
    ("raw", "rounded"),
    [("1.005", "1.01"), ("1.004", "1.00"), ("2.5", "2.50")],
    ids=["half-up", "down", "pad"],
)
def test_round_cents(raw, rounded):
    assert round_cents(Decimal(raw)) == Decimal(rounded)

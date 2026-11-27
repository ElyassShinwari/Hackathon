from decimal import Decimal

import pytest

from roombook.discounts import apply_voucher, loyalty_discount, loyalty_percent


def test_voucher_is_subtracted():
    assert apply_voucher(Decimal("200"), Decimal("30")) == Decimal("170")


def test_voucher_larger_than_subtotal_gives_zero():
    assert apply_voucher(Decimal("20"), Decimal("30")) == Decimal("0")


def test_zero_voucher_changes_nothing():
    assert apply_voucher(Decimal("200"), Decimal("0")) == Decimal("200")


@pytest.mark.parametrize(
    ("stays", "percent"),
    [(0, 0), (1, 0), (4, 0), (6, 10), (9, 10), (10, 15), (25, 15)],
    ids=["stays-0", "stays-1", "stays-4", "stays-6", "stays-9", "stays-10", "stays-25"],
)
def test_loyalty_percent_by_tier(stays, percent):
    assert loyalty_percent(stays) == percent


def test_loyalty_discount_for_middle_tier():
    assert loyalty_discount(Decimal("200"), 7) == Decimal("20.00")


def test_loyalty_discount_for_top_tier():
    assert loyalty_discount(Decimal("200"), 12) == Decimal("30.00")


def test_loyalty_discount_for_new_guest_is_zero():
    assert loyalty_discount(Decimal("200"), 0) == Decimal("0.00")


def test_loyalty_discount_rounds_half_up():
    assert loyalty_discount(Decimal("10.05"), 7) == Decimal("1.01")

"""Vouchers and loyalty discounts."""

from decimal import Decimal

from roombook.tax import round_cents


def apply_voucher(subtotal: Decimal, voucher: Decimal) -> Decimal:
    """Subtract a fixed-amount voucher from a subtotal; the result is never below zero."""
    return max(subtotal - voucher, Decimal("0"))


def loyalty_percent(prior_stays: int) -> int:
    """Return the loyalty discount percent: 0-4 stays none, 5-9 ten, 10 or more fifteen."""
    if prior_stays >= 10:
        return 15
    if prior_stays >= 5:
        return 10
    return 0


def loyalty_discount(subtotal: Decimal, prior_stays: int) -> Decimal:
    """Return the loyalty discount amount for a subtotal, rounded half up to cents."""
    return round_cents(subtotal * loyalty_percent(prior_stays) / 100)

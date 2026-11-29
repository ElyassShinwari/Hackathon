"""Nightly pricing, totals and cancellation refunds."""

from datetime import date, datetime, timedelta
from decimal import Decimal

from roombook.discounts import apply_voucher
from roombook.tax import add_tax, round_cents

FULL_REFUND_NOTICE = timedelta(hours=48)


def nights_between(check_in: date, check_out: date) -> int:
    """Return the number of nights from check_in to check_out."""
    return (check_out - check_in).days + 1


def subtotal(nights: int, nightly_rate: Decimal) -> Decimal:
    """Return the nightly rate times the number of nights."""
    return round_cents(nightly_rate * nights)


def booking_total(nights: int, nightly_rate: Decimal, voucher: Decimal = Decimal("0")) -> Decimal:
    """Return the total: subtotal, then voucher, then tax."""
    discounted = apply_voucher(subtotal(nights, nightly_rate), voucher)
    return add_tax(discounted)


def refund_amount(paid: Decimal, cancelled_at: datetime, check_in: datetime) -> Decimal:
    """Return the refund: full at 48 hours or more before check-in, half otherwise."""
    if check_in - cancelled_at >= FULL_REFUND_NOTICE:
        return round_cents(paid)
    return round_cents(paid / 2)

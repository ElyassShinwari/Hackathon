from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from roombook.pricing import booking_total, refund_amount, subtotal

CHECK_IN = datetime(2026, 12, 10, 15, 0)


def test_subtotal_is_rate_times_nights():
    assert subtotal(3, Decimal("100")) == Decimal("300.00")


def test_subtotal_keeps_cents():
    assert subtotal(2, Decimal("89.99")) == Decimal("179.98")


def test_subtotal_of_zero_nights_is_zero():
    assert subtotal(0, Decimal("100")) == Decimal("0.00")


def test_total_adds_tax_to_subtotal():
    assert booking_total(2, Decimal("100")) == Decimal("240.00")


def test_total_of_single_night():
    assert booking_total(1, Decimal("50")) == Decimal("60.00")


def test_total_rounds_tax_half_up():
    assert booking_total(1, Decimal("10.05")) == Decimal("12.06")


def test_refund_is_full_well_before_check_in():
    cancelled = CHECK_IN - timedelta(hours=72)
    assert refund_amount(Decimal("200"), cancelled, CHECK_IN) == Decimal("200.00")


def test_refund_is_full_a_week_before_check_in():
    cancelled = CHECK_IN - timedelta(days=7)
    assert refund_amount(Decimal("150.50"), cancelled, CHECK_IN) == Decimal("150.50")


def test_refund_is_half_on_the_day_before():
    cancelled = CHECK_IN - timedelta(hours=24)
    assert refund_amount(Decimal("200"), cancelled, CHECK_IN) == Decimal("100.00")


def test_refund_is_half_just_under_notice_period():
    cancelled = CHECK_IN - timedelta(hours=47)
    assert refund_amount(Decimal("200"), cancelled, CHECK_IN) == Decimal("100.00")


def test_refund_is_half_after_check_in_time():
    cancelled = CHECK_IN + timedelta(hours=1)
    assert refund_amount(Decimal("200"), cancelled, CHECK_IN) == Decimal("100.00")


@pytest.mark.parametrize(
    ("hours", "expected"),
    [(100, "80.00"), (60, "80.00"), (12, "40.00")],
    ids=["hours-100", "hours-60", "hours-12"],
)
def test_refund_by_notice(hours, expected):
    cancelled = CHECK_IN - timedelta(hours=hours)
    assert refund_amount(Decimal("80"), cancelled, CHECK_IN) == Decimal(expected)

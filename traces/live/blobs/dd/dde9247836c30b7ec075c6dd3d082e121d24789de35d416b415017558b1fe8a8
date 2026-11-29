"""Room tax."""

from decimal import ROUND_HALF_UP, Decimal

TAX_RATE = Decimal("0.20")
CENT = Decimal("0.01")


def round_cents(amount: Decimal) -> Decimal:
    """Round an amount half up to whole cents."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def tax_on(amount: Decimal) -> Decimal:
    """Return the room tax (20 percent) on an amount, rounded half up to cents."""
    return round_cents(amount * TAX_RATE)


def add_tax(amount: Decimal) -> Decimal:
    """Return the amount plus its room tax."""
    return round_cents(amount) + tax_on(amount)

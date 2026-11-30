"""Decimal money helpers.

Requirements: NFR-SAP-0008
"""
from decimal import ROUND_HALF_UP, Context, Decimal

CONTEXT = Context(prec=28, rounding=ROUND_HALF_UP)


def to_decimal(value) -> Decimal:
    """Decimal from the string of a stored float or number, never from the binary value.

    Requirements: NFR-SAP-0004
    """
    return value if isinstance(value, Decimal) else CONTEXT.create_decimal(str(value))


def convert(amount: Decimal, rate: Decimal) -> Decimal:
    """Convert an amount with the rate Odoo returns for the sale date.

    Requirements: BR-SAP-0005, NFR-SAP-0008
    """
    return CONTEXT.multiply(amount, rate)


def round_half_up(amount: Decimal, rounding: Decimal) -> Decimal:
    """Round to a multiple of ``rounding`` (the currency rounding), halves away from zero.

    Requirements: BR-SAP-0005, NFR-SAP-0004, NFR-SAP-0008
    """
    steps = CONTEXT.divide(amount, rounding).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    return CONTEXT.multiply(steps, rounding).quantize(rounding.normalize() if rounding >= 1 else rounding)

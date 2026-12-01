"""Proration by calendar days.

Requirements: NFR-SAP-0008
"""
from decimal import Decimal

from .money import CONTEXT


def _days(start, end) -> int:
    return max((end - start).days + 1, 0)


def prorate(value: Decimal, period: tuple, effective: tuple) -> Decimal:
    """The share of a value for the calendar days of ``effective`` inside ``period`` (inclusive dates).

    Requirements: FR-SAP-0006, NFR-SAP-0008
    """
    days = _days(max(period[0], effective[0]), min(period[1], effective[1]))
    return CONTEXT.divide(CONTEXT.multiply(value, Decimal(days)), Decimal(_days(*period)))

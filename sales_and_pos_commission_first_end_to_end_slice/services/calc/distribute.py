"""Distribute a total over weights without losing a cent.

Requirements: NFR-SAP-0008
"""
from decimal import Decimal

from ..base.exceptions import CalcError
from .money import CONTEXT, round_half_up


def distribute(total: Decimal, weights: list, rounding: Decimal) -> list:
    """Split a total by weight; the rounding difference goes to the largest weight (first on a tie).

    Requirements: NFR-SAP-0004, NFR-SAP-0008
    """
    weight_sum = sum(weights, Decimal('0'))
    if not weights or weight_sum <= 0:
        raise CalcError('Weights must add up to more than zero')
    parts = [round_half_up(CONTEXT.divide(CONTEXT.multiply(total, weight), weight_sum), rounding)
             for weight in weights]
    parts[weights.index(max(weights))] += total - sum(parts, Decimal('0'))
    return parts

"""Rule amounts and caps.

Requirements: NFR-SAP-0008
"""
from decimal import Decimal
from typing import Optional

from ..base.exceptions import CalcError
from .money import CONTEXT
from .types import ZERO, Amount, LineCtx, RuleTerms

HUNDRED = Decimal('100')


def _percent(base: Decimal, rate: Decimal) -> Decimal:
    return CONTEXT.divide(CONTEXT.multiply(base, rate), HUNDRED)


def _flat(rule, ctx, attainment):
    base = ctx.net_sales
    return Amount(base, rule.rate_percent, 'base x rate', _percent(base, rule.rate_percent))


def _tiered(rule, ctx, attainment):
    for band in rule.tiers:
        start, end, rate = band
        if attainment >= start and (end is None or attainment < end):
            return Amount(ctx.net_sales, rate, 'base x tier rate',
                          _percent(ctx.net_sales, rate), tier=band)
    return Amount(ctx.net_sales, ZERO, 'no tier reached', ZERO)


def _accelerator(rule, ctx, attainment):
    base = ctx.net_sales
    if attainment <= rule.milestone_percent:
        return Amount(base, rule.rate_percent, 'milestone not passed', ZERO)
    share = CONTEXT.divide(attainment - rule.milestone_percent, attainment)
    return Amount(base, rule.rate_percent, 'base after milestone x rate',
                  _percent(CONTEXT.multiply(base, share), rule.rate_percent))


def _fixed_bonus(rule, ctx, attainment):
    return Amount(ctx.net_sales, ZERO, 'fixed bonus', rule.fixed_amount)


def _spiff(rule, ctx, attainment):
    return Amount(ctx.quantity, rule.fixed_amount, 'units x amount per unit',
                  CONTEXT.multiply(ctx.quantity, rule.fixed_amount))


def _margin(rule, ctx, attainment):
    floor = _percent(ctx.net_sales, rule.margin_floor_percent)
    base = max(ctx.net_sales - ctx.cost - floor, ZERO)
    return Amount(base, rule.rate_percent, 'margin above floor x rate',
                  _percent(base, rule.rate_percent))


_CALCULATORS = {
    'flat': _flat, 'tiered': _tiered, 'accelerator': _accelerator,
    'fixed_bonus': _fixed_bonus, 'spiff': _spiff, 'margin': _margin,
}


def rule_amount(rule: RuleTerms, ctx: LineCtx, attainment: Decimal) -> Amount:
    """The unrounded amount of one rule on one line, with the base, rate and formula behind it.

    Requirements: FR-SAP-0012, FR-SAP-0013, FR-SAP-0014, NFR-SAP-0008
    """
    calculator = _CALCULATORS.get(rule.rule_type)
    if calculator is None:
        raise CalcError('Unknown rule type %s' % rule.rule_type)
    return calculator(rule, ctx, attainment)


def apply_caps(amount: Decimal, running_total: Decimal, cap: Optional[Decimal],
               budget_left: Optional[Decimal], individual_left: Optional[Decimal]) -> tuple:
    """Limit an amount by the rule cap (less what was already earned), the budget and the individual maximum.

    Returns (payable, capped).

    Requirements: FR-SAP-0015, NFR-SAP-0008
    """
    room = [limit for limit in (
        None if cap is None else cap - running_total, budget_left, individual_left)
        if limit is not None]
    payable = max(min([amount] + room), ZERO)
    return payable, amount - payable

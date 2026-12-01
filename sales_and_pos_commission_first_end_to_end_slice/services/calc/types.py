"""Frozen inputs and results of the pure calculation core.

Requirements: NFR-SAP-0008
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

ZERO = Decimal('0')


@dataclass(frozen=True)
class LineCtx:
    """One sale line as the rules see it.

    Requirements: NFR-SAP-0008
    """
    channel: str = ''
    category: str = ''
    net_sales: Decimal = ZERO
    cost: Decimal = ZERO
    quantity: Decimal = ZERO


@dataclass(frozen=True)
class RuleTerms:
    """The terms of one rule; tiers are (from, to or None, rate) bands on attainment percent.

    Requirements: NFR-SAP-0008
    """
    rule_type: str
    rate_percent: Decimal = ZERO
    fixed_amount: Decimal = ZERO
    milestone_percent: Decimal = ZERO
    margin_floor_percent: Decimal = ZERO
    tiers: tuple = ()


@dataclass(frozen=True)
class VersionTerms:
    """The terms of a plan version that the calculation needs.

    Requirements: NFR-SAP-0008
    """
    rules: tuple = ()
    cap: Optional[Decimal] = None
    rounding: Decimal = Decimal('0.01')


@dataclass(frozen=True)
class Share:
    """A participant's percentage of the credit for a sale.

    Requirements: NFR-SAP-0008
    """
    employee_id: int
    role: str
    percent: Decimal


@dataclass(frozen=True)
class Amount:
    """The explainable result of one rule on one line.

    Requirements: NFR-SAP-0008
    """
    base: Decimal
    rate: Decimal
    formula: str
    amount: Decimal
    tier: Optional[tuple] = None


@dataclass(frozen=True)
class MatchResult:
    """Whether a condition tree matched, and why not.

    Requirements: NFR-SAP-0008
    """
    matched: bool
    reason: str = ''


@dataclass(frozen=True)
class CondNode:
    """A group (all/any of children) or a leaf (dimension in/eq values, optionally negated).

    Requirements: NFR-SAP-0008
    """
    node_type: str = 'leaf'
    logic: str = 'all'
    children: tuple = ()
    dimension: str = ''
    operator: str = 'in'
    values: tuple = ()
    negate: bool = False

"""Rule condition trees.

Requirements: NFR-SAP-0008
"""
from dataclasses import fields
from decimal import Decimal, InvalidOperation

from ..base.exceptions import CalcError
from .types import CondNode, LineCtx, MatchResult

MAX_DEPTH = 3
MAX_CONDITIONS = 30
OPERATORS = ('in', 'not_in', 'eq', 'gte', 'lte')
LOGICS = ('all', 'any')
NODE_TYPES = ('group', 'leaf')
DIMENSIONS = tuple(field.name for field in fields(LineCtx))
_NEEDS = {'in': 'needs', 'not_in': 'must not be', 'eq': 'needs',
          'gte': 'needs at least', 'lte': 'needs at most'}


def _check_shape(node: CondNode, depth: int = 1) -> int:
    """Raise when the tree is too deep or too large; return its number of conditions."""
    if node.node_type not in NODE_TYPES:
        raise CalcError('Unknown node type %r' % node.node_type)
    if node.logic not in LOGICS:
        raise CalcError('Unknown logic %r' % node.logic)
    if depth > MAX_DEPTH:
        raise CalcError('Conditions are nested more than %s levels deep' % MAX_DEPTH)
    if node.node_type != 'group':
        return 1
    return sum(_check_shape(child, depth + 1) for child in node.children)


def _number(value) -> Decimal:
    """A Decimal from a rule value or a line figure, built from its string."""
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise CalcError('%r is not a number' % (value,))


def _compare(operator: str, actual, values: tuple) -> bool:
    """Whether the line's figure meets the operator against the rule's values."""
    if operator == 'in':
        return actual in values
    if operator == 'not_in':
        return actual not in values
    if len(values) != 1:
        raise CalcError('Operator %s takes exactly one value' % operator)
    if operator == 'eq':
        return actual == values[0] or str(actual) == str(values[0])
    if operator == 'gte':
        return _number(actual) >= _number(values[0])
    return _number(actual) <= _number(values[0])


def _needs(operator: str, negate: bool) -> str:
    """The words that say what a leaf needs, for the reason text."""
    if negate:
        return 'must not be' if operator in ('in', 'eq') else 'must not match'
    return _NEEDS[operator]


def _leaf(node: CondNode, ctx: LineCtx) -> MatchResult:
    if node.operator not in OPERATORS:
        raise CalcError('Unknown operator %r' % node.operator)
    if node.dimension not in DIMENSIONS:
        raise CalcError('Unknown dimension %r' % node.dimension)
    actual = getattr(ctx, node.dimension)
    found = _compare(node.operator, actual, node.values)
    if found != node.negate:
        return MatchResult(True)
    needed = ', '.join(str(value) for value in node.values)
    return MatchResult(False, '%s is %s, %s %s' % (
        node.dimension, actual, _needs(node.operator, node.negate), needed))


def _walk(node: CondNode, ctx: LineCtx) -> MatchResult:
    if node.node_type != 'group':
        return _leaf(node, ctx)
    results = [_walk(child, ctx) for child in node.children]
    if node.logic == 'any':
        if not results or any(result.matched for result in results):
            return MatchResult(True)
        return MatchResult(False, ' and '.join(result.reason for result in results))
    failed = next((result for result in results if not result.matched), None)
    return failed or MatchResult(True)


def evaluate(node: CondNode, ctx: LineCtx) -> MatchResult:
    """Whether the line meets the condition tree, with the reason when it does not.

    Requirements: FR-SAP-0016, NFR-SAP-0008
    """
    if _check_shape(node) > MAX_CONDITIONS:
        raise CalcError('More than %s conditions' % MAX_CONDITIONS)
    return _walk(node, ctx)

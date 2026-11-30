"""Rule condition trees.

Requirements: NFR-SAP-0008
"""
from ..base.exceptions import CalcError
from .types import CondNode, LineCtx, MatchResult

MAX_DEPTH = 3
MAX_CONDITIONS = 30


def _check_shape(node: CondNode, depth: int = 1) -> int:
    """Raise when the tree is too deep or too large; return its number of conditions."""
    if depth > MAX_DEPTH:
        raise CalcError('Conditions are nested more than %s levels deep' % MAX_DEPTH)
    if node.node_type != 'group':
        return 1
    return sum(_check_shape(child, depth + 1) for child in node.children)


def _leaf(node: CondNode, ctx: LineCtx) -> MatchResult:
    actual = getattr(ctx, node.dimension)
    found = actual in node.values
    needed = ', '.join(str(value) for value in node.values)
    if node.negate:
        found = not found
        if not found:
            return MatchResult(False, '%s is %s, must not be %s' % (node.dimension, actual, needed))
    elif not found:
        return MatchResult(False, '%s is %s, needs %s' % (node.dimension, actual, needed))
    return MatchResult(True)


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

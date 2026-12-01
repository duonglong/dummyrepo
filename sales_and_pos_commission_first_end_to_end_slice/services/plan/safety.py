"""Safety checks of a plan version's rules, run before the version is approved.

Requirements: FR-SAP-0017
"""
from dataclasses import dataclass

# dimension -> the field of a condition that holds its values (ids), or None for a number or a key
SET_FIELDS = {
    'product': 'product_ids', 'category': 'product_categ_ids', 'product_tag': 'product_tag_ids',
    'partner': 'partner_ids', 'partner_tag': 'partner_category_ids', 'pos_config': 'pos_config_ids',
    'team': 'team_ids', 'pricelist': 'pricelist_ids', 'role': 'role_ids',
}
NUMBER_DIMENSIONS = ('net_sales', 'quantity', 'margin', 'discount')
# the rule types whose pay is a percentage of the sale
PERCENT_RULE_TYPES = ('flat', 'tiered', 'accelerator', 'margin')
# the channels a plan's channel setting lets through
PLAN_CHANNELS = {'pos': {'pos'}, 'sale': {'sale'}, 'both': {'pos', 'sale'}}


@dataclass(frozen=True)
class Finding:
    """One safety finding: its code, the rules it names and the text shown to the administrator.

    Requirements: FR-SAP-0017
    """
    code: str
    rules: "incentive.rule"
    text: str


def condition_values(node) -> frozenset:
    """The values a test node compares with, as a set (ids, one key or one number).

    Requirements: FR-SAP-0017
    """
    field_name = SET_FIELDS.get(node.dimension)
    if field_name:
        return frozenset(node[field_name].ids)
    if node.dimension in NUMBER_DIMENSIONS:
        return frozenset([node.value_number])
    return frozenset([node.value_key] if node.value_key else [])


def _tree(rule) -> tuple:
    """The rule's conditions as one ALL group of nested tuples: ('leaf', node) or ('group', logic, children)."""
    def build(node):
        if node.node_type == 'leaf':
            return ('leaf', node)
        return ('group', node.logic, tuple(build(child) for child in children_of[node.id]))

    children_of = {}
    for node in rule.condition_ids.sorted(lambda n: (n.sequence, n.id)):
        children_of.setdefault(node.parent_id.id, []).append(node)
    for node in rule.condition_ids:
        children_of.setdefault(node.id, [])
    return ('group', 'all', tuple(build(node) for node in children_of.get(False, [])))


def _signature(tree) -> tuple:
    """A comparable form of a tree: the same conditions in any order give the same signature."""
    if tree[0] == 'leaf':
        node = tree[1]
        return ('leaf', node.dimension, node.operator, bool(node.negate),
                tuple(sorted(condition_values(node), key=str)))
    return ('group', tree[1], tuple(sorted((_signature(child) for child in tree[2]), key=str)))


def _flatten_all(tree, leaves: list, others: list) -> None:
    """Collect the leaves that must all hold; groups of ANY go to ``others``."""
    if tree[0] == 'leaf':
        leaves.append(tree[1])
    elif tree[1] == 'all':
        for child in tree[2]:
            _flatten_all(child, leaves, others)
    else:
        others.append(tree)


def _never_matches(trees: list, channels: set) -> bool:
    """Whether no sale can satisfy every tree of ``trees`` at once, on a plan that pays ``channels``."""
    leaves, others = [], []
    for tree in trees:
        _flatten_all(tree, leaves, others)
    if any(all(_never_matches([child], channels) for child in group[2]) for group in others if group[2]):
        return True
    return _leaves_conflict(leaves, channels)


def _leaves_conflict(leaves: list, channels: set) -> bool:
    """Whether the tests on one dimension contradict each other (a range with no number, no value left)."""
    positive, excluded, low, high = {}, {}, {}, {}
    positive['channel'] = set(channels)
    for node in leaves:
        values = condition_values(node)
        keep = node.operator in ('in', 'eq') and not node.negate
        drop = (node.operator in ('in', 'eq') and node.negate) or (node.operator == 'not_in' and not node.negate)
        if keep:
            positive[node.dimension] = positive.get(node.dimension, set(values)) & values
        elif drop:
            excluded.setdefault(node.dimension, set()).update(values)
        elif node.dimension in NUMBER_DIMENSIONS and not node.negate and values:
            number = next(iter(values))
            if node.operator == 'gte':
                low[node.dimension] = max(low.get(node.dimension, number), number)
            elif node.operator == 'lte':
                high[node.dimension] = min(high.get(node.dimension, number), number)
    if any(not (allowed - excluded.get(dimension, set())) for dimension, allowed in positive.items()):
        return True
    return any(low[dimension] > high[dimension] for dimension in low if dimension in high)


def _dates_clash(rule) -> bool:
    return bool(rule.date_from and rule.date_to and rule.date_from > rule.date_to)


def _dates_disjoint(rule, other) -> bool:
    ends_before = rule.date_to and other.date_from and rule.date_to < other.date_from
    starts_after = rule.date_from and other.date_to and rule.date_from > other.date_to
    return bool(ends_before or starts_after)


def _names(rules, joiner: str = ' and ') -> str:
    return joiner.join(rules.mapped('name'))


def findings(version) -> list:
    """Every safety finding of the version's rules: never matching, identical, overlapping, uncapped.

    Requirements: FR-SAP-0017

    Rules are read with the rights of the caller. Two rules that both name a stacking group
    have a stacking policy and are not compared.
    """
    env = version.env
    channels = PLAN_CHANNELS.get(version.plan_id.channel, {'pos', 'sale'})
    rules = version.rule_ids.sorted(lambda rule: (rule.priority, rule.id))
    trees = {rule.id: _tree(rule) for rule in rules}
    result = []
    never = rules.filtered(lambda rule: _dates_clash(rule) or _never_matches([trees[rule.id]], channels))
    for rule in never:
        result.append(Finding('never_matches', rule, env._("%(rule)s can never match.", rule=rule.name)))
    live = rules - never
    for index, rule in enumerate(live):
        for other in live[index + 1:]:
            finding = _pair_finding(env, rule, other, trees, channels)
            if finding:
                result.append(finding)
    for rule in live.filtered(lambda r: r.amount_mode == 'percent' and r.rule_type in PERCENT_RULE_TYPES):
        if not (rule.rule_cap_amount or version.cap_amount or version.budget_amount):
            result.append(Finding('uncapped_percent', rule, env._(
                "%(rule)s pays a percentage with no cap, and the plan has no budget.", rule=rule.name)))
    return result


def _pair_finding(env, rule, other, trees: dict, channels: set):
    """The finding of two rules of the same kind that can fire on one sale without a stacking policy."""
    pair = rule | other
    if rule.rule_type != other.rule_type or (rule.stacking_group and other.stacking_group):
        return None
    if _dates_disjoint(rule, other) or _never_matches([trees[rule.id], trees[other.id]], channels):
        return None
    if _signature(trees[rule.id]) == _signature(trees[other.id]):
        return Finding('identical_conditions', pair, env._(
            "%(rules)s overlap: their conditions are identical.", rules=_names(pair)))
    return Finding('overlap', pair, env._(
        "%(rules)s overlap: both can pay on one sale and neither names a stacking group.", rules=_names(pair)))

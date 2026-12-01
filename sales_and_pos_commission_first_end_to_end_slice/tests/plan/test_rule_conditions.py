"""Rule condition tree limits and copy.

Requirements: FR-SAP-0016
"""
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..test_plan_acceptance import PlanCommon


@tagged('post_install', '-at_install')
class TestRuleConditions(PlanCommon):
    """Requirements: FR-SAP-0016."""

    def _node(self, rule, parent=None, node_type='leaf', **extra):
        vals = {'rule_id': rule.id, 'node_type': node_type}
        if node_type == 'group':
            vals['logic'] = 'any'
        else:
            vals.update({'dimension': 'channel', 'operator': 'eq', 'value_key': 'pos'})
        if parent:
            vals['parent_id'] = parent.id
        vals.update(extra)
        return self.env['incentive.rule.condition'].with_user(self.u_bob).create(vals)

    def test_depth_is_counted_from_one(self):
        rule = self._version().rule_ids
        root = self._node(rule, node_type='group')
        leaf = self._node(rule, root)
        self.assertEqual((root.depth, leaf.depth), (1, 2))

    def test_depth_four_refused_message_names_three(self):
        rule = self._version().rule_ids
        level2 = self._node(rule, self._node(rule, node_type='group'), 'group')
        level3 = self._node(rule, level2, 'group')
        with self.assertRaises(ValidationError) as caught:
            self._node(rule, level3)
        self.assertIn('at most 3 levels', str(caught.exception))

    def test_thirty_conditions_accepted_thirty_first_refused_message_names_thirty(self):
        rule = self._version().rule_ids
        root = self._node(rule, node_type='group')
        for _ in range(29):
            self._node(rule, root)
        self.assertEqual(rule.condition_count, 30)
        with self.assertRaises(ValidationError) as caught:
            self._node(rule, root)
        self.assertIn('at most 30 conditions', str(caught.exception))

    def test_limit_is_per_rule(self):
        version = self._version()
        other = self.env['incentive.rule'].with_user(self.u_bob).create({
            'version_id': version.id, 'name': 'Second', 'rule_type': 'flat'})
        root = self._node(version.rule_ids[0], node_type='group')
        for _ in range(29):
            self._node(version.rule_ids[0], root)
        self._node(other)

    def test_group_must_hold_children_of_its_own_rule_and_a_leaf_holds_none(self):
        version = self._version()
        rule = version.rule_ids
        other = self.env['incentive.rule'].with_user(self.u_bob).create({
            'version_id': version.id, 'name': 'Second', 'rule_type': 'flat'})
        group = self._node(rule, node_type='group')
        leaf = self._node(rule, group)
        with self.assertRaises(ValidationError):
            self._node(other, group)
        with self.assertRaises(ValidationError):
            self._node(rule, leaf)

    def test_leaf_needs_a_test_and_group_needs_a_logic(self):
        rule = self._version().rule_ids
        with self.assertRaises(ValidationError):
            self._node(rule, dimension=False)
        with self.assertRaises(ValidationError):
            self._node(rule, node_type='group', logic=False)

    def test_group_cannot_sit_inside_itself(self):
        rule = self._version().rule_ids
        group = self._node(rule, node_type='group')
        with self.assertRaises(ValidationError):
            group.write({'parent_id': group.id})

    def test_moving_a_subtree_that_makes_depth_four_is_refused(self):
        rule = self._version().rule_ids
        top = self._node(rule, node_type='group')
        mid = self._node(rule, top, 'group')
        self._node(rule, mid)
        branch = self._node(rule, node_type='group')
        self._node(rule, self._node(rule, branch, 'group'))
        with self.assertRaises(ValidationError) as caught:
            branch.write({'parent_id': mid.id})
        self.assertIn('at most 3 levels', str(caught.exception))

    def test_group_turned_into_leaf_with_children_is_refused(self):
        rule = self._version().rule_ids
        group = self._node(rule, node_type='group')
        self._node(rule, group)
        with self.assertRaises(ValidationError):
            group.write({'node_type': 'leaf', 'dimension': 'channel', 'operator': 'eq'})

    def test_moving_a_group_to_another_rule_with_its_children_is_refused(self):
        version = self._version()
        rule = version.rule_ids
        other = self.env['incentive.rule'].with_user(self.u_bob).create({
            'version_id': version.id, 'name': 'Second', 'rule_type': 'flat'})
        group = self._node(rule, node_type='group')
        self._node(rule, group)
        with self.assertRaises(ValidationError):
            group.write({'rule_id': other.id})

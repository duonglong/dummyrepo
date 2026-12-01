"""Acceptance tests of EMPTY-27 (rule safety checks before approval, the rule simulator).

Requirements: FR-SAP-0016, FR-SAP-0017, FR-SAP-0018
Scenarios: SC-SAP-0016-1, SC-SAP-0017-1, SC-SAP-0018-1

Names the design leaves open (decided here, in the module note): the safety check runs when the
reviewer approves a version in testing (FR-SAP-0017 'refuse to move the version to approved'); the
refusal is an IncentiveRefusal (a UserError) whose text lists each finding and names the rules by
their names ('R1 and R2 overlap'). The simulator is the transient incentive.simulator.wizard
(version_id, line_ids) with action_simulate(); a sample line (incentive.simulator.line) holds
channel, category_id, quantity, base_amount, employee_id or a picked pos_order_id / sale_order_id,
and after the run matched_rule_ids, skipped_text (one line per skipped rule), amount.
The wizard is driven through create() and action_simulate(): the form step (its fields are not
named by the design) is left to the build and its screen check.
"""
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common_m2 import M2Common


@tagged('post_install', '-at_install')
class TestRuleSafetyAcceptance(M2Common):
    """Requirements: FR-SAP-0017. Scenario: SC-SAP-0017-1."""

    def _phones(self, name, rate, **extra):
        return dict(self._flat(rate, name=name, conditions=[self._category_condition(self.phones)]), **extra)

    def _refused(self, version):
        with self.assertRaises(UserError) as caught:
            self._approve(version)
        self.assertNotEqual(version.state, 'approved')
        return str(caught.exception)

    def test_overlap_without_stacking_is_refused_and_lists_both_rules(self):
        version = self._testing_version([self._phones('R1', 2.0), self._phones('R2', 3.0)], budget_amount=100000.0)
        message = self._refused(version)
        self.assertIn('R1 and R2 overlap', message)
        self.assertEqual(version.state, 'testing', 'the version stays in testing')

    def test_overlap_with_a_stacking_group_is_allowed(self):
        version = self._testing_version([
            self._phones('R1', 2.0, stacking_group='phones'),
            self._phones('R2', 3.0, stacking_group='phones')], budget_amount=100000.0)
        self._approve(version)
        self.assertEqual(version.state, 'approved')

    def test_rule_that_can_never_match_is_flagged(self):
        never = self._flat(2.0, name='Never', conditions=[
            {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'gte', 'value_number': 100.0},
            {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'lte', 'value_number': 50.0}])
        version = self._testing_version([never], budget_amount=100000.0)
        message = self._refused(version)
        self.assertIn('Never', message)

    def test_identical_conditions_are_flagged(self):
        version = self._testing_version([self._phones('Twin A', 2.0), self._phones('Twin B', 2.0)],
                                        budget_amount=100000.0)
        message = self._refused(version)
        self.assertIn('Twin A', message)
        self.assertIn('Twin B', message)

    def test_uncapped_percentage_rule_without_budget_is_flagged(self):
        version = self._testing_version([self._flat(2.0, name='Open ended')])
        message = self._refused(version)
        self.assertIn('Open ended', message)

    def test_budget_or_rule_cap_clears_the_uncapped_finding(self):
        with_budget = self._testing_version([self._flat(2.0, name='Budgeted')], budget_amount=5000.0)
        self._approve(with_budget)
        self.assertEqual(with_budget.state, 'approved')
        with_cap = self._testing_version([self._flat(2.0, name='Capped', rule_cap_amount=300.0)])
        self._approve(with_cap)
        self.assertEqual(with_cap.state, 'approved')

    def test_clean_version_is_approved(self):
        version = self._testing_version([self._phones('R1', 2.0, rule_cap_amount=100.0)])
        self._approve(version)
        self.assertEqual(version.state, 'approved')


@tagged('post_install', '-at_install')
class TestRuleSimulatorAcceptance(M2Common):
    """Requirements: FR-SAP-0018, FR-SAP-0016. Scenarios: SC-SAP-0018-1, SC-SAP-0016-1 (matching part)."""

    def _wizard(self, version, lines, user=None):
        wizard = self.env['incentive.simulator.wizard'].with_user(user or self.adm).create({
            'version_id': version.id,
            'line_ids': [Command.create(line) for line in lines]})
        wizard.action_simulate()
        return wizard

    def _line(self, **values):
        return dict({'channel': 'pos', 'quantity': 1.0, 'base_amount': 100.0, 'employee_id': self.anna.id}, **values)

    def test_skipped_rule_is_explained_and_no_earning_is_written(self):
        version = self._testing_version([dict(
            self._flat(2.0, name='R1'), conditions=[self._category_condition(self.phones)])], budget_amount=1000.0)
        before = self.env['incentive.earning'].search_count([])
        wizard = self._wizard(version, [self._line(category_id=self.tablets.id)])
        line = wizard.line_ids
        self.assertFalse(line.matched_rule_ids)
        self.assertIn('R1', line.skipped_text)
        self.assertIn('category is Tablets, needs Phones', line.skipped_text)
        self.assertEqual(self.env['incentive.earning'].search_count([]), before, 'the simulator writes no earning')
        self.assertFalse(self.env['incentive.credit'].search_count([]))

    def test_matched_rule_shows_the_amount_flat_two_percent(self):
        version = self._testing_version([self._flat(2.0, name='Flat 2')], budget_amount=1000.0)
        line = self._wizard(version, [self._line(base_amount=1234.56)]).line_ids
        self.assertEqual(line.matched_rule_ids.mapped('name'), ['Flat 2'])
        self.assertEqual(line.amount, 24.69)

    def test_two_sample_lines_list_matched_and_skipped_rules(self):
        version = self._testing_version([
            dict(self._flat(2.0, name='Phones 2'), conditions=[self._category_condition(self.phones)]),
            self._flat(1.0, name='Everything 1', stacking_group='x')], budget_amount=1000.0)
        wizard = self._wizard(version, [self._line(category_id=self.phones.id),
                                        self._line(category_id=self.tablets.id)])
        phones_line, tablets_line = wizard.line_ids.sorted('id')
        self.assertIn('Phones 2', phones_line.matched_rule_ids.mapped('name'))
        self.assertIn('Phones 2', tablets_line.skipped_text)
        self.assertNotIn('Phones 2', tablets_line.matched_rule_ids.mapped('name'))

    def test_all_group_matches_pos_phones_but_not_sales_phones(self):
        rule = dict(self._flat(2.0, name='Phones on POS'), conditions=[
            self._category_condition(self.phones), self._channel_condition('pos')])
        version = self._testing_version([rule], budget_amount=1000.0)
        wizard = self._wizard(version, [self._line(channel='pos', category_id=self.phones.id),
                                        self._line(channel='sale', category_id=self.phones.id)])
        pos_line, sale_line = wizard.line_ids.sorted('id')
        self.assertEqual(pos_line.matched_rule_ids.mapped('name'), ['Phones on POS'])
        self.assertFalse(sale_line.matched_rule_ids)
        self.assertIn('Phones on POS', sale_line.skipped_text)

    def test_sample_line_can_be_picked_from_an_existing_sales_order(self):
        version = self._testing_version([self._flat(2.0, name='Flat 2')], kind='sales_rep',
                                        milestone='so_confirmed', budget_amount=1000.0)
        product = self._product('Picked item', 1000.0)
        order = self._sale_order(self.rep_user, [(product, 1, 1000.0, 0.0, 0.0)])
        line = self._wizard(version, [{'sale_order_id': order.id}]).line_ids
        self.assertEqual(line.matched_rule_ids.mapped('name'), ['Flat 2'])
        self.assertEqual(line.amount, 20.0)

    def test_sample_line_can_be_picked_from_an_existing_pos_order(self):
        version = self._testing_version([self._flat(2.0, name='Flat 2')], budget_amount=1000.0)
        product = self._product('Picked pos item', 500.0)
        order = self._pos_order(self.anna, [(product, 1, 0.0)])
        line = self._wizard(version, [{'pos_order_id': order.id}]).line_ids
        self.assertEqual(line.amount, 10.0)

    def test_cashier_and_supervisor_cannot_use_the_simulator(self):
        version = self._testing_version([self._flat(2.0)], budget_amount=1000.0)
        for user in (self.cashier_user, self.sup):
            with self.assertRaises(AccessError):
                self.env['incentive.simulator.wizard'].with_user(user).create({'version_id': version.id})

    def test_rule_nested_four_levels_is_still_refused(self):
        """Inherited constraint of EMPTY-26 (guard: it passes before this task)."""
        version = self._testing_version([self._flat(2.0, name='Deep')], budget_amount=1000.0)
        rule = version.rule_ids
        parent = False
        with self.assertRaises(ValidationError) as caught:
            for _ in range(4):
                parent = self.env['incentive.rule.condition'].create({
                    'rule_id': rule.id, 'node_type': 'group', 'logic': 'all', 'parent_id': parent and parent.id})
        self.assertIn('3', str(caught.exception))

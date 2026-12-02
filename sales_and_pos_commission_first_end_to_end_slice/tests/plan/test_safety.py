"""Rule safety findings of a plan version.

Requirements: FR-SAP-0017
"""
from odoo.tests import tagged

from ...services.plan import safety
from ..common_m2 import M2Common


@tagged('post_install', '-at_install')
class TestSafetyFindings(M2Common):
    """Requirements: FR-SAP-0017."""

    def _codes(self, rules, **terms):
        version = self._testing_version(rules, **terms)
        return sorted(finding.code for finding in safety.findings(version))

    def _phones(self, name, rate, **extra):
        return dict(self._flat(rate, name=name, conditions=[self._category_condition(self.phones)]), **extra)

    def test_overlap_names_both_rules(self):
        version = self._testing_version([self._phones('R1', 2.0), self._phones('R2', 3.0)], budget_amount=10.0)
        texts = [finding.text for finding in safety.findings(version)]
        self.assertTrue(any('R1 and R2 overlap' in text for text in texts), texts)

    def test_disjoint_categories_do_not_overlap(self):
        tablets = dict(self._flat(2.0, name='T', conditions=[self._category_condition(self.tablets)]))
        self.assertEqual(self._codes([self._phones('P', 2.0), tablets], budget_amount=10.0), [])

    def test_different_rule_types_may_share_a_sale(self):
        bonus = dict(self._phones('Bonus', 0.0), rule_type='fixed_bonus', amount_mode='fixed', fixed_amount=5.0)
        self.assertEqual(self._codes([self._phones('R1', 2.0), bonus], budget_amount=10.0), [])

    def test_two_channel_tests_that_exclude_each_other_never_match(self):
        rule = self._flat(2.0, name='Both', conditions=[self._channel_condition('pos'), self._channel_condition('sale')])
        self.assertEqual(self._codes([rule], budget_amount=10.0), ['never_matches'])

    def test_value_both_included_and_excluded_never_matches(self):
        excluded = dict(self._category_condition(self.phones), operator='not_in')
        rule = dict(self._flat(2.0, name='Contradiction', conditions=[self._category_condition(self.phones), excluded]))
        self.assertEqual(self._codes([rule], budget_amount=10.0), ['never_matches'])

    def test_any_group_with_one_possible_branch_can_match(self):
        group = {'node_type': 'group', 'logic': 'any'}
        rule = self._flat(2.0, name='Any', conditions=[group])
        version = self._testing_version([rule], budget_amount=10.0)
        self.assertEqual(safety.findings(version), [])

    def test_number_range_with_minimum_above_maximum_never_matches(self):
        """Requirements: FR-SAP-0017. Net sales at least 500 and at most 100 can never hold."""
        low = {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'gte', 'value_number': 500.0}
        high = {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'lte', 'value_number': 100.0}
        rule = self._flat(2.0, name='Range', conditions=[low, high])
        self.assertEqual(self._codes([rule], budget_amount=10.0), ['never_matches'])

    def test_number_range_that_can_hold_is_not_flagged(self):
        low = {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'gte', 'value_number': 100.0}
        high = {'node_type': 'leaf', 'dimension': 'net_sales', 'operator': 'lte', 'value_number': 500.0}
        rule = self._flat(2.0, name='Range', conditions=[low, high])
        self.assertEqual(self._codes([rule], budget_amount=10.0), [])

    def test_rule_starting_after_it_ends_never_matches(self):
        """Requirements: FR-SAP-0017."""
        rule = dict(self._flat(2.0, name='Dates'), date_from='2026-12-31', date_to='2026-01-01')
        self.assertEqual(self._codes([rule], budget_amount=10.0), ['never_matches'])

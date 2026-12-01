"""Placement of events into the next open period.

Requirements: BR-SAP-0006, FR-SAP-0048
"""
from datetime import date
from unittest.mock import patch

from odoo.tests import tagged

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestPlacement(M2Common):
    """Requirements: BR-SAP-0006, FR-SAP-0048."""

    def _place(self, day, company=None):
        return service('engine.placement').target_period(self.env, company or self.company, day)

    def test_no_period_at_all_creates_the_month_of_the_date(self):
        placed = self._place(date(2027, 5, 17))
        self.assertEqual((placed.date_from, placed.date_to), (date(2027, 5, 1), date(2027, 5, 31)))

    def test_placing_twice_reuses_the_created_period(self):
        self.assertEqual(self._place(date(2027, 5, 17)), self._place(date(2027, 5, 2)))

    def test_a_date_before_every_period_goes_to_the_first_open_one(self):
        january = self._period(2027, 1)
        self.assertEqual(self._place(date(2026, 12, 30)), january)

    def test_each_company_gets_its_own_period(self):
        placed_a = self._place(date(2027, 5, 17))
        company_b = self.env['res.company'].create({'name': 'Placement Company B'})
        placed_b = self._place(date(2027, 5, 17), company_b)
        self.assertNotEqual(placed_a, placed_b)
        self.assertEqual(placed_b.company_id, company_b)

    def test_placement_reads_the_state_under_the_row_lock(self):
        """target_period locks the period row before it reads the state (review Q2)."""
        december = self._period(2026, 12)
        statements = []
        original = type(self.env.cr).execute

        def spy(cr, query, *args, **kwargs):
            statements.append(str(query))
            return original(cr, query, *args, **kwargs)

        with patch.object(type(self.env.cr), 'execute', spy):
            self.assertEqual(self._place(date(2026, 12, 5)), december)
        self.assertTrue(any('FOR UPDATE' in query and 'incentive_period' in query for query in statements))

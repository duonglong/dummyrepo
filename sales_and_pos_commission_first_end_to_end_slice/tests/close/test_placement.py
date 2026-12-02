"""Placement of events into the next open period.

Requirements: BR-SAP-0006, FR-SAP-0048
"""
from datetime import date
from unittest.mock import patch

from psycopg2.errors import UniqueViolation

from odoo.exceptions import ConcurrencyError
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

    def test_placement_locks_the_returned_period_before_reading_its_state(self):
        """target_period locks the row of the period it returns, then reads the state (review Q2, R2-2)."""
        december = self._period(2026, 12)
        events = []
        original_execute = type(self.env.cr).execute
        original_invalidate = type(december).invalidate_recordset

        def spy_execute(cr, query, params=None, *args, **kwargs):
            if 'FOR UPDATE' in str(query) and 'incentive_period' in str(query):
                events.append(('lock', params[0]))
            return original_execute(cr, query, params, *args, **kwargs)

        def spy_invalidate(records, *args, **kwargs):
            if records._name == 'incentive.period':
                events.append(('read_state', records.id))
            return original_invalidate(records, *args, **kwargs)

        with patch.object(type(self.env.cr), 'execute', spy_execute), \
                patch.object(type(december), 'invalidate_recordset', spy_invalidate):
            self.assertEqual(self._place(date(2026, 12, 5)), december)
        self.assertEqual(events[:2], [('lock', december.id), ('read_state', december.id)])

    def test_a_lost_creation_race_is_retried_by_odoo_not_failed(self):
        """A duplicate month the snapshot cannot see raises ConcurrencyError, which Odoo retries (R2-1)."""
        model = type(self.env['incentive.period'])
        placement = service('engine.placement')
        with patch.object(model, 'create', side_effect=UniqueViolation('duplicate')), \
                patch.object(model, 'search', return_value=self.env['incentive.period']), \
                self.assertRaises(ConcurrencyError):
            placement._create_period(
                self.env, self.company, placement._month_period_values(self.company, date(2031, 1, 1)))

    def test_a_lost_creation_race_with_a_visible_row_returns_that_row(self):
        """When the winner's row is visible, it is locked and returned (R2-1)."""
        winner = self._period(2031, 2)
        model = type(self.env['incentive.period'])
        placement = service('engine.placement')
        with patch.object(model, 'create', side_effect=UniqueViolation('duplicate')):
            found = placement._create_period(
                self.env, self.company, placement._month_period_values(self.company, date(2031, 2, 1)))
        self.assertEqual(found, winner)

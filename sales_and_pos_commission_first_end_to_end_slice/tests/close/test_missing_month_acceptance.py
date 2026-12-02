"""Acceptance tests of EMPTY-52: a sale dated in a month with no period creates that month.

Requirements: BR-SAP-0006, FR-SAP-070
Scenarios: SC-SAP-070-01

Names decided here (the design leaves them open): ``target_period(env, company, day, source=None)`` takes the
creating source as a record (a sale order); the audit event ``period_created`` is written on the new period and
its old/new values or note carry the source model and id (or the word ``unknown`` without a source);
``incentive.period.created_by_source`` is a non-empty Char for a period created by placement.
A real race of two database sessions cannot run inside one test transaction: the two-sales scenario is tested as
two placements in a row, and the ON CONFLICT insert itself is left to the build's own test.
"""
from datetime import date

from odoo.tests import tagged

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestMissingMonthAcceptance(M2Common):
    """Requirements: BR-SAP-0006, FR-SAP-070. Scenario: SC-SAP-070-01."""

    def _place(self, day, source=None, company=None):
        return service('engine.placement').target_period(
            self.env, company or self.company, day, source=source)

    def _count(self, company=None):
        return self.env['incentive.period'].search_count([('company_id', '=', (company or self.company).id)])

    def _creation_events(self, period):
        return self.env['incentive.audit.event'].search([
            ('action', '=', 'period_created'), ('res_model', '=', 'incentive.period'), ('res_id', '=', period.id)])

    def _sale(self):
        return self._sale_order(self.rep_user, [(self._product('Missing month item', 100.0), 1, 100.0, 0.0, 0.0)])

    def test_missing_december_is_created_and_counts_there(self):
        self._set_period_state(self._period(2026, 11), 'locked')
        january = self._period(2027, 1)
        sale = self._sale()
        placed = self._place(date(2026, 12, 30), source=sale)
        self.assertNotEqual(placed, january)
        self.assertEqual((placed.date_from, placed.date_to), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual((placed.state, placed.company_id), ('open', self.company))

    def test_the_creation_is_audited_with_the_sale_as_source(self):
        self._set_period_state(self._period(2026, 11), 'locked')
        self._period(2027, 1)
        sale = self._sale()
        placed = self._place(date(2026, 12, 30), source=sale)
        self.env.flush_all()
        events = self._creation_events(placed)
        self.assertEqual(len(events), 1)
        text = ' '.join(str(value) for value in (events.old_values, events.new_values, events.note))
        self.assertIn('sale.order', text)
        self.assertIn(str(sale.id), text)
        self.assertTrue(placed.created_by_source, 'the period list shows which source created the month')

    def test_a_placement_without_a_source_audits_unknown(self):
        placed = self._place(date(2026, 12, 30))
        self.env.flush_all()
        events = self._creation_events(placed)
        self.assertEqual(len(events), 1)
        text = ' '.join(str(value) for value in (events.old_values, events.new_values, events.note))
        self.assertIn('unknown', text)

    def test_an_existing_open_month_is_reused_and_nothing_is_created(self):
        december = self._period(2026, 12)
        before = self._count()
        placed = self._place(date(2026, 12, 30), source=self._sale())
        self.assertEqual(placed, december)
        self.assertEqual(self._count(), before)
        self.assertFalse(self._creation_events(december))

    def test_a_frozen_month_moves_the_sale_on_without_creating_a_period(self):
        december = self._period(2026, 12)
        self._set_period_state(december, 'frozen')
        january = self._period(2027, 1)
        before = self._count()
        placed = self._place(date(2026, 12, 30), source=self._sale())
        self.assertEqual(placed, january)
        self.assertEqual(self._count(), before)

    def test_a_date_before_the_first_period_creates_its_own_month(self):
        """The month of the date is created even when a later month is open (BR-SAP-0006 answer of 2026-12-01)."""
        january = self._period(2027, 1)
        placed = self._place(date(2026, 12, 30), source=self._sale())
        self.assertNotEqual(placed, january)
        self.assertEqual(placed.date_from, date(2026, 12, 1))

    def test_two_sales_of_the_same_missing_month_create_it_once(self):
        first = self._place(date(2026, 12, 10), source=self._sale())
        second = self._place(date(2026, 12, 20), source=self._sale())
        self.assertEqual(first, second)
        december = self.env['incentive.period'].search([
            ('company_id', '=', self.company.id), ('date_from', '=', date(2026, 12, 1)),
            ('date_to', '=', date(2026, 12, 31))])
        self.assertEqual(december, first)

    def test_another_company_gets_no_period(self):
        company_b = self.env['res.company'].create({'name': 'Missing Month Company B'})
        before = self._count(company_b)
        self._place(date(2026, 12, 30), source=self._sale())
        self.assertEqual(self._count(company_b), before)
        self.assertEqual(before, 0)

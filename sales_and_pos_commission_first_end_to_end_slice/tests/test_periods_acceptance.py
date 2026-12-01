"""Acceptance tests of EMPTY-31 (periods: preview with anomalies, freeze, next-open-period placement).

Requirements: BR-SAP-0006, FR-SAP-0048
Scenarios: SC-SAP-0048-1

Names the design leaves open (decided here, in the module note): services.close.period.preview(period)
writes one incentive.period.anomaly per finding (period_id, kind, res_model, res_id) and returns them;
services.close.period.freeze(period) sets state 'frozen' and frozen_on and writes an
incentive.audit.event on the period; freezing a period that is not open is refused with a UserError;
services.engine.placement.target_period(env, company, date) is the published signature.
The period form buttons (Run preview, Freeze) are a view step the build covers.
"""
from datetime import date

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common_m2 import M2Common, service


class PeriodCommon(M2Common):

    def _anomalies(self, period, kind=None):
        domain = [('period_id', '=', period.id)] + ([('kind', '=', kind)] if kind else [])
        return self.env['incentive.period.anomaly'].search(domain)

    def _target_period(self, day, company=None):
        return service('engine.placement').target_period(self.env, company or self.company, day)


@tagged('post_install', '-at_install')
class TestPeriodPreviewFreezeAcceptance(PeriodCommon):
    """Requirements: FR-SAP-0048. Scenario: SC-SAP-0048-1."""

    def test_preview_lists_two_missing_attribution_anomalies(self):
        december = self._period(2026, 12)
        first = self._paid_pos_order_no_employee(day='2026-12-03')
        second = self._paid_pos_order_no_employee(day='2026-12-04')
        service('close.period').preview(december)
        anomalies = self._anomalies(december, 'missing_attribution')
        self.assertEqual(len(anomalies), 2)
        self.assertEqual(set(anomalies.mapped('res_id')), {first.id, second.id})
        self.assertEqual(set(anomalies.mapped('res_model')), {'pos.order'})

    def test_attributed_orders_are_not_anomalies(self):
        december = self._period(2026, 12)
        self._paid_pos_order_no_employee(day='2026-12-03')
        self._pos_order(self.anna, [(self._product('Attributed item', 50.0), 1, 0.0)], day='2026-12-04')
        service('close.period').preview(december)
        self.assertEqual(len(self._anomalies(december, 'missing_attribution')), 1)

    def test_orders_of_another_month_are_not_counted(self):
        december = self._period(2026, 12)
        self._paid_pos_order_no_employee(day='2026-11-20')
        service('close.period').preview(december)
        self.assertFalse(self._anomalies(december, 'missing_attribution'))

    def test_preview_twice_does_not_double_the_anomalies(self):
        december = self._period(2026, 12)
        self._paid_pos_order_no_employee(day='2026-12-03')
        service('close.period').preview(december)
        service('close.period').preview(december)
        self.assertEqual(len(self._anomalies(december, 'missing_attribution')), 1)

    def test_freeze_stamps_the_period_and_writes_an_audit_event(self):
        december = self._period(2026, 12)
        service('close.period').freeze(december)
        self.assertEqual(december.state, 'frozen')
        self.assertTrue(december.frozen_on)
        events = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.period'), ('res_id', '=', december.id)])
        self.assertTrue(events, 'the state change is audited')

    def test_freezing_twice_is_refused(self):
        december = self._period(2026, 12)
        service('close.period').freeze(december)
        with self.assertRaises(UserError):
            service('close.period').freeze(december)

    def test_freezing_a_locked_period_is_refused(self):
        december = self._period(2026, 12)
        self._lock(december)
        with self.assertRaises(UserError):
            service('close.period').freeze(december)
        self.assertEqual(december.state, 'locked')

    @mute_logger('odoo.sql_db')
    def test_a_period_is_unique_per_company_and_dates(self):
        self._period(2026, 12)
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env['incentive.period'].create({
                'name': 'Duplicate', 'company_id': self.company.id,
                'date_from': date(2026, 12, 1), 'date_to': date(2026, 12, 31)})

    def test_reviewer_reads_periods_but_cannot_change_them(self):
        december = self._period(2026, 12)
        self.assertEqual(december.with_user(self.reviewer).state, 'open')
        with self.assertRaises(AccessError):
            december.with_user(self.reviewer).write({'name': 'Renamed'})
        with self.assertRaises((AccessError, UserError)):
            service('close.period').freeze(december.with_user(self.reviewer))


@tagged('post_install', '-at_install')
class TestPlacementAcceptance(PeriodCommon):
    """Requirements: BR-SAP-0006, FR-SAP-0048. Scenario: SC-SAP-0048-1 (event after freeze)."""

    def test_an_open_period_is_returned_for_a_date_inside_it(self):
        december = self._period(2026, 12)
        self.assertEqual(self._target_period(date(2026, 12, 30)), december)

    def test_event_after_freeze_goes_to_january(self):
        december = self._period(2026, 12)
        self._period(2027, 1)
        service('close.period').freeze(december)
        placed = self._target_period(date(2026, 12, 30))
        self.assertEqual((placed.date_from, placed.date_to), (date(2027, 1, 1), date(2027, 1, 31)))

    def test_locked_november_sends_a_november_date_to_december(self):
        november, december = self._period(2026, 11), self._period(2026, 12)
        self._lock(november)
        self.assertEqual(self._target_period(date(2026, 11, 30)), december)

    def test_the_next_period_is_created_with_continuous_dates_when_missing(self):
        december = self._period(2026, 12)
        service('close.period').freeze(december)
        self.assertFalse(self.env['incentive.period'].search([
            ('company_id', '=', self.company.id), ('date_from', '>', date(2026, 12, 31))]))
        placed = self._target_period(date(2026, 12, 15))
        self.assertEqual(placed.company_id, self.company)
        self.assertEqual(placed.state, 'open')
        self.assertEqual(placed.date_from, date(2027, 1, 1), 'the new period starts the day after December ends')

    def test_a_frozen_period_followed_by_a_locked_one_skips_both(self):
        december, january = self._period(2026, 12), self._period(2027, 1)
        service('close.period').freeze(december)
        self._lock(january)
        placed = self._target_period(date(2026, 12, 30))
        self.assertEqual(placed.date_from, date(2027, 2, 1))

    def test_periods_of_another_company_are_never_returned(self):
        company_b = self.env['res.company'].create({'name': 'Period Company B'})
        own = self._period(2026, 12)
        other = self.env['incentive.period'].create({
            'name': '2026-12 B', 'company_id': company_b.id,
            'date_from': date(2026, 12, 1), 'date_to': date(2026, 12, 31)})
        placed = self._target_period(date(2026, 12, 10))
        self.assertNotEqual(placed, other)
        self.assertEqual(placed, own)
        self.assertEqual(placed.company_id, self.company)

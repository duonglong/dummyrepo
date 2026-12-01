"""Acceptance tests of EMPTY-39 (attainment snapshot with stored forecast, target revision simulation).

Requirements: FR-SAP-0007, FR-SAP-0008, FR-SAP-0027 (attainment half)
Scenarios: SC-SAP-0007-1, SC-SAP-0008-1

Names the design leaves open (decided here, in the module note): the stored attainment is refreshed by
services.target.attainment.refresh_all(env), the daily cron's entry point; the simulation dialog
incentive.simulation.wizard is driven with Form (target_id and new_target_value), then
action_simulate() fills result_html, which names each assignee with the current and the new attainment
as 'NN.NN%'. The assignment columns are the design's: actual_amount, variance, attained_percent,
forecast_value, forecast_percent. The refund-treatment and quotation-weight variants of the forecast are
not tested: the spec gives no figures for them.
"""
from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from .common_engine import EngineCommon, service


class AttainmentCommon(EngineCommon):

    def _scenario(self, gross=False):
        """Paid orders of 1210.00 (1000.00 + 210.00 tax) and a staff purchase of 100.00, target 2000.00."""
        self._periods()
        staff = self.env['res.partner'].create({'name': 'Staff Buyer', 'category_id': [Command.set(self.staff_tag.ids)]})
        version = self._plan(
            'cashier', [self._flat(2.0)], milestone='pos_paid', basis='order_amount',
            gross_or_net='gross' if gross else 'net', excluded_partner_category_ids=[Command.set(self.staff_tag.ids)])
        target, assignment = self._target(self.anna, version, 2000.0, date(2026, 12, 1), date(2026, 12, 31))
        taxed = self._product('Taxed item', 1000.0, tax=self.tax21)
        plain = self._product('Staff item', 100.0)
        orders = [self._pos_order(self.anna, [(taxed, 1, 0.0)], day='2026-12-05'),
                  self._pos_order(self.anna, [(plain, 1, 0.0)], day='2026-12-06', partner=staff)]
        for order, day in zip(orders, ('2026-12-05', '2026-12-06')):
            self._ingest('pos_paid', order, day)
        self._run()
        return version, target, assignment


@tagged('post_install', '-at_install')
class TestAttainmentAcceptance(AttainmentCommon):
    """Requirements: FR-SAP-0007. Scenario: SC-SAP-0007-1."""

    def test_net_basis_excludes_tax_and_staff_purchase(self):
        version, target, assignment = self._scenario()
        with freeze_time('2026-12-10 12:00:00'):
            service('target.attainment').refresh_all(self.env)
        self.assertEqual(assignment.actual_amount, 1000.0)
        self.assertEqual(assignment.variance, -1000.0)
        self.assertEqual(assignment.attained_percent, 50.0)

    def test_gross_basis_counts_the_tax(self):
        version, target, assignment = self._scenario(gross=True)
        with freeze_time('2026-12-10 12:00:00'):
            service('target.attainment').refresh_all(self.env)
        self.assertEqual(assignment.actual_amount, 1210.0, 'staff purchase still excluded, tax counted')
        self.assertEqual(assignment.attained_percent, 60.5)

    def test_forecast_is_a_linear_run_rate_of_the_period(self):
        version, target, assignment = self._scenario()
        with freeze_time('2026-12-10 12:00:00'):
            service('target.attainment').refresh_all(self.env)
        # 1000.00 after 10 of 31 days: 3100.00 (up to 3444.44 when the 10th is not yet counted)
        self.assertGreaterEqual(assignment.forecast_value, 3100.0)
        self.assertLessEqual(assignment.forecast_value, 3445.0)
        self.assertEqual(assignment.forecast_percent, round(assignment.forecast_value / 2000.0 * 100, 2))

    def test_refresh_twice_gives_the_same_stored_values(self):
        version, target, assignment = self._scenario()
        attainment = service('target.attainment')
        with freeze_time('2026-12-10 12:00:00'):
            attainment.refresh_all(self.env)
            first = (assignment.actual_amount, assignment.variance, assignment.attained_percent,
                     assignment.forecast_value, assignment.forecast_percent)
            attainment.refresh_all(self.env)
        second = (assignment.actual_amount, assignment.variance, assignment.attained_percent,
                  assignment.forecast_value, assignment.forecast_percent)
        self.assertEqual(first, second)

    def test_training_till_order_is_counted_nowhere(self):
        """The attainment half of SC-SAP-0027-1 (FR-SAP-0027): no attainment is recorded."""
        self._periods()
        version = self._plan('cashier', [self._flat(2.0)], milestone='pos_paid', basis='order_amount')
        target, assignment = self._target(self.anna, version, 2000.0, date(2026, 12, 1), date(2026, 12, 31))
        self.config.incentive_is_training = True
        order = self._pos_order(self.anna, [(self._product('Training item', 200.0), 1, 0.0)], day='2026-12-05')
        self._process('pos_paid', order, '2026-12-05')
        with freeze_time('2026-12-10 12:00:00'):
            service('target.attainment').refresh_all(self.env)
        self.assertEqual(assignment.actual_amount, 0.0)
        self.assertEqual(assignment.attained_percent, 0.0)

    def test_cashier_sees_own_assignments_only(self):
        version, target, assignment = self._scenario()
        other_target, other = self._target(self.ben, version, 500.0, date(2026, 12, 1), date(2026, 12, 31),
                                           name='Ben target')
        seen = self.env['incentive.target.assignment'].with_user(self.cashier_user).search([])
        self.assertEqual(seen.employee_id, self.anna)


@tagged('post_install', '-at_install')
class TestTargetSimulationAcceptance(AttainmentCommon):
    """Requirements: FR-SAP-0008. Scenario: SC-SAP-0008-1."""

    def _wizard(self, target, user=None, value=1600.0):
        model = self.env['incentive.simulation.wizard'].with_user(user or self.adm).with_context(
            active_model='incentive.target', active_id=target.id, default_target_id=target.id)
        form = Form(model)
        form.new_target_value = value
        return form.save()

    def _refreshed(self):
        version, target, assignment = self._scenario()
        with freeze_time('2026-12-10 12:00:00'):
            service('target.attainment').refresh_all(self.env)
        return version, target, assignment

    def test_simulation_shows_the_new_attainment_and_stores_nothing(self):
        version, target, assignment = self._refreshed()
        self.env.flush_all()
        self.env.cr.execute('SELECT write_date, target_amount FROM incentive_target WHERE id = %s', (target.id,))
        target_before = self.env.cr.fetchone()
        self.env.cr.execute('SELECT write_date, actual_amount, attained_percent FROM incentive_target_assignment '
                            'WHERE id = %s', (assignment.id,))
        assignment_before = self.env.cr.fetchone()
        counts_before = [self.env[m].search_count([]) for m in
                         ('incentive.target', 'incentive.target.assignment', 'incentive.earning')]
        wizard = self._wizard(target)
        wizard.action_simulate()
        self.assertIn('62.50', wizard.result_html, 'the new attainment of 1000.00 against 1600.00')
        self.assertIn('50.00', wizard.result_html, 'the current attainment')
        self.assertIn(self.anna.name, wizard.result_html)
        self.env.flush_all()
        self.assertEqual(target.target_amount, 2000.0, 'the target still reads 2000.00')
        self.env.cr.execute('SELECT write_date, target_amount FROM incentive_target WHERE id = %s', (target.id,))
        self.assertEqual(self.env.cr.fetchone(), target_before)
        self.env.cr.execute('SELECT write_date, actual_amount, attained_percent FROM incentive_target_assignment '
                            'WHERE id = %s', (assignment.id,))
        self.assertEqual(self.env.cr.fetchone(), assignment_before)
        self.assertEqual([self.env[m].search_count([]) for m in
                          ('incentive.target', 'incentive.target.assignment', 'incentive.earning')], counts_before)

    def test_manager_outside_the_team_cannot_simulate(self):
        version, target, assignment = self._refreshed()
        with self.assertRaises((AccessError, UserError)):
            wizard = self._wizard(target, user=self.mgr_other)
            wizard.action_simulate()

    def test_manager_of_the_assignee_can_simulate(self):
        version, target, assignment = self._refreshed()
        self.anna.parent_id = self.eva
        wizard = self._wizard(target, user=self.mgr)
        wizard.action_simulate()
        self.assertIn('62.50', wizard.result_html)

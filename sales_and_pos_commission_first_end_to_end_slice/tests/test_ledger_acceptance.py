"""Acceptance tests of EMPTY-34 (credit and earning ledger: first end-to-end flat and tiered sales commission).

Requirements: BR-SAP-0001, BR-SAP-0002, FR-SAP-0012, FR-SAP-0031, FR-SAP-0039 (calculated and failed halves),
FR-SAP-0040, FR-SAP-0041, FR-SAP-0042, NFR-SAP-0003
Scenarios: SC-SAP-0012-1, SC-SAP-0031-1, SC-SAP-0039-1, SC-SAP-0040-1, SC-SAP-0041-1, SC-SAP-0042-1

Names the design leaves open (decided here, in the module note): the earning's snapshot fields are
eligible_base, conversion_rate, rate_date, amount, version_id, rule_id, employee_id, period_id, state and
formula (the task names the others without a field name); a partial payment gives one earned earning of
the paid share and a pending one of the rest; the tiered attainment is read from the assignment's
actual_amount, which the tests set by SQL (the stub of the task); the 'no rate' failure uses a currency
that has no rate at all; two parallel jobs are run as two runs over the same reset event, since a test
holds one cursor (the unique key and the one-row-per-key outcome are what is checked).
"""
from datetime import date

from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

from .common_m2 import M2Common, service

BUDGET = 1000000.0


class LedgerCommon(M2Common):

    def _cashier_plan(self, rules, **terms):
        self._periods()
        values = dict(milestone='pos_paid', basis='order_amount', budget_amount=BUDGET)
        values.update(terms)
        return self._plan('cashier', rules, **values)

    def _pos(self, price, day='2026-12-02', employee=None):
        product = self._product('Ledger item %s' % price, price)
        return self._pos_order(employee or self.anna, [(product, 1, 0.0)], day=day)

    def _event(self, record):
        return self.env['incentive.source.event'].search([
            ('res_model', '=', record._name), ('res_id', '=', record.id)], order='id')

    def _set_state(self, earning, state):
        self.env.cr.execute('UPDATE incentive_earning SET state = %s WHERE id = %s', (state, earning.id))
        earning.invalidate_recordset()

    def _one_earning(self, price=100.0, rate=10.0):
        self._cashier_plan([self._flat(rate)])
        order = self._pos(price)
        self._process('pos_paid', order, '2026-12-02')
        earning = self._earnings(self.anna)
        self.assertEqual(len(earning), 1)
        return earning, order

    def _other_currency(self):
        code = 'EUR' if self.currency.name != 'EUR' else 'USD'
        currency = self.env['res.currency'].with_context(active_test=False).search([('name', '=', code)], limit=1)
        currency.active = True
        return currency


@tagged('post_install', '-at_install')
class TestFlatTieredEarningAcceptance(LedgerCommon):
    """Requirements: FR-SAP-0012, FR-SAP-0040. Scenarios: SC-SAP-0012-1, SC-SAP-0040-1."""

    def test_flat_two_percent_of_1234_56_earns_24_69(self):
        self._cashier_plan([self._flat(2.0)])
        order = self._pos(1234.56)
        self._process('pos_paid', order, '2026-12-02')
        earning = self._earnings(self.anna)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.eligible_base, 1234.56)
        self.assertEqual(earning.amount, 24.69)

    def _tier_rule(self):
        return dict(name='Tiers', rule_type='tiered', amount_mode='percent', tier_ids=[
            Command.create({'from_percent': 0.0, 'to_percent': 80.0, 'rate_percent': 1.0}),
            Command.create({'from_percent': 80.0, 'to_percent': 0.0, 'rate_percent': 2.0})])

    def _tier_case(self, actual):
        version = self._cashier_plan([self._tier_rule()])
        target, assignment = self._target(self.anna, version, 10000.0, date(2026, 12, 1), date(2026, 12, 31))
        self.env.cr.execute('UPDATE incentive_target_assignment SET actual_amount = %s WHERE id = %s',
                            (actual, assignment.id))
        assignment.invalidate_recordset()
        self._process('pos_paid', self._pos(1000.0), '2026-12-02')
        return self._earnings(self.anna)

    def test_tier_above_eighty_percent_earns_two_percent(self):
        earning = self._tier_case(8500.0)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.amount, 20.0)

    def test_tier_below_eighty_percent_earns_one_percent(self):
        earning = self._tier_case(5000.0)
        self.assertEqual(earning.amount, 10.0)

    def test_foreign_currency_sale_stores_the_conversion_snapshot(self):
        other = self._other_currency()
        self.env['res.currency.rate'].create({
            'currency_id': other.id, 'name': date(2026, 12, 2), 'rate': 0.92, 'company_id': self.company.id})
        self._periods()
        plan = self.env['incentive.plan'].create({
            'name': 'Plan in %s' % other.name, 'company_id': self.company.id, 'owner_id': self.adm.id,
            'template_kind': 'sales_rep', 'currency_id': other.id})
        version = plan.version_ids.sorted('number')[:1]
        version.rule_ids.unlink()
        version.write({'date_start': date(2026, 1, 1), 'recovery_method': 'carry_forward',
                       'milestone': 'so_confirmed', 'basis': 'order_amount', 'budget_amount': BUDGET})
        self.env['incentive.rule'].create(dict({'version_id': version.id, 'priority': 10}, **self._flat(2.0)))
        version.with_user(self.adm).action_submit_testing()
        version.with_user(self.reviewer).action_approve()
        with freeze_time('2026-01-01'):
            version.with_user(self.adm).action_schedule()
            version.with_user(self.adm)._cron_activate()
        product = self._product('Foreign item', 1000.0)
        order = self._sale_order(self.rep_user, [(product, 1, 1000.0, 0.0, 0.0)], day='2026-12-02', confirm=True)
        self._process('so_confirmed', order, '2026-12-02')
        earning = self._earnings(self.ben)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.eligible_base, 920.0)
        self.assertEqual(earning.conversion_rate, 0.92)
        self.assertEqual(earning.rate_date, date(2026, 12, 2))
        self.assertEqual(earning.amount, 18.4)

    def test_earning_carries_the_whole_calculation_snapshot(self):
        earning, order = self._one_earning()
        version = self.env['incentive.plan.version'].search([('state', '=', 'active')], limit=1)
        self.assertEqual(earning.version_id, version)
        self.assertEqual(earning.rule_id, version.rule_ids)
        self.assertEqual(earning.employee_id, self.anna)
        self.assertEqual(earning.company_id, self.company)
        self.assertEqual(earning.period_id, self._period(2026, 12))
        self.assertEqual((earning.eligible_base, earning.amount), (100.0, 10.0))
        self.assertTrue(earning.formula)
        self.assertTrue(earning.earning_key)
        self.assertTrue(earning.state)

    def test_credit_is_stored_for_the_participant(self):
        earning, order = self._one_earning()
        credits = self.env['incentive.credit'].search([('company_id', '=', self.company.id)])
        self.assertTrue(credits)
        self.assertEqual(len(set(credits.mapped('credit_key'))), len(credits), 'the credit key is unique')


@tagged('post_install', '-at_install')
class TestEngineFlowAcceptance(LedgerCommon):
    """Requirements: FR-SAP-0039, FR-SAP-0041, BR-SAP-0002, NFR-SAP-0003. Scenarios: SC-SAP-0039-1, SC-SAP-0041-1."""

    def test_queued_event_gives_no_earning_until_the_job_runs(self):
        self._cashier_plan([self._flat(10.0)])
        order = self._pos(100.0)
        event = self._event(order)
        self.assertEqual(event.state, 'pending')
        self.assertFalse(self._earnings(self.anna), 'no earning yet')
        self._run()
        self.assertEqual(event.state, 'done')
        self.assertEqual(len(self._earnings(self.anna)), 1)

    def test_event_with_a_plan_currency_without_rate_fails_with_the_error(self):
        broken = self.env['res.currency'].create({'name': 'ZZZ', 'symbol': 'Z', 'rounding': 0.01})
        self._periods()
        plan = self.env['incentive.plan'].create({
            'name': 'No rate plan', 'company_id': self.company.id, 'owner_id': self.adm.id,
            'template_kind': 'cashier', 'currency_id': broken.id})
        version = plan.version_ids.sorted('number')[:1]
        version.rule_ids.unlink()
        version.write({'date_start': date(2026, 1, 1), 'recovery_method': 'carry_forward',
                       'milestone': 'pos_paid', 'basis': 'order_amount', 'budget_amount': BUDGET})
        self.env['incentive.rule'].create(dict({'version_id': version.id, 'priority': 10}, **self._flat(2.0)))
        version.with_user(self.adm).action_submit_testing()
        version.with_user(self.reviewer).action_approve()
        with freeze_time('2026-01-01'):
            version.with_user(self.adm).action_schedule()
            version.with_user(self.adm)._cron_activate()
        order = self._pos(100.0)
        with mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            self._run()
        event = self._event(order)
        self.assertEqual(event.state, 'failed')
        self.assertIn('rate', (event.error or '').lower())
        self.assertFalse(self._earnings(self.anna))

    def test_event_processed_again_leaves_one_earning(self):
        earning, order = self._one_earning()
        self.assertEqual(earning.amount, 10.0)
        self._ingest('pos_paid', order, '2026-12-02')           # the same event arrives again
        self._run()
        self.env.cr.execute("UPDATE incentive_source_event SET state = 'pending'")   # and a retry
        self._run()
        again = self._earnings(self.anna)
        self.assertEqual(len(again), 1)
        self.assertEqual(again.amount, 10.0)

    def test_two_jobs_over_the_same_event_leave_one_earning(self):
        self._cashier_plan([self._flat(10.0)])
        order = self._pos(100.0)
        self._run()
        self.env.cr.execute("UPDATE incentive_source_event SET state = 'pending'")
        self._run()
        self._run()
        self.assertEqual(len(self._earnings(self.anna)), 1)

    @mute_logger('odoo.sql_db')
    def test_the_ledger_holds_one_row_per_earning_key(self):
        earning, order = self._one_earning()
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            earning.copy({'earning_key': earning.earning_key})
        self.assertEqual(len(self._earnings(self.anna)), 1)

    def test_event_after_freeze_is_calculated_into_january(self):
        self._cashier_plan([self._flat(10.0)])
        self._set_period_state(self._period(2026, 12), 'frozen')
        order = self._pos(100.0, day='2026-12-30')
        self._process('pos_paid', order, '2026-12-30')
        earning = self._earnings(self.anna)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.period_id.date_from, date(2027, 1, 1))


@tagged('post_install', '-at_install')
class TestLedgerRulesAcceptance(LedgerCommon):
    """Requirements: BR-SAP-0001, FR-SAP-0042. Scenario: SC-SAP-0042-1."""

    def test_amount_cannot_be_edited(self):
        earning, order = self._one_earning()
        with self.assertRaises(IncentiveRefusal) as caught:
            earning.write({'amount': 99.0})
        self.assertEqual(caught.exception.code, 'ledger_immutable')
        self.assertEqual(earning.amount, 10.0)

    def test_base_and_conversion_rate_cannot_be_edited(self):
        earning, order = self._one_earning()
        for values in ({'eligible_base': 1.0}, {'conversion_rate': 2.0}):
            with self.assertRaises(IncentiveRefusal) as caught:
                earning.write(values)
            self.assertEqual(caught.exception.code, 'ledger_immutable')

    def test_an_earning_cannot_be_deleted(self):
        earning, order = self._one_earning()
        with self.assertRaises(UserError):
            earning.unlink()
        self.assertTrue(earning.exists())

    def test_reversed_earning_cannot_become_approved(self):
        earning, order = self._one_earning()
        self._set_state(earning, 'reversed')
        with self.assertRaises(UserError):
            earning.write({'state': 'approved'})
        self.assertEqual(earning.state, 'reversed')

    def test_forbidden_transitions_are_refused(self):
        earning, order = self._one_earning()
        for start, target in (('estimated', 'earned'), ('pending', 'approved'), ('held', 'approved'),
                              ('reversed', 'earned'), ('reconciled', 'earned')):
            self._set_state(earning, start)
            with self.assertRaises(UserError, msg='%s -> %s' % (start, target)):
                earning.write({'state': target})
            self.assertEqual(earning.state, start)

    def test_allowed_transitions_pass(self):
        earning, order = self._one_earning()
        edges = (('estimated', 'pending'), ('pending', 'earned'), ('pending', 'reversed'),
                 ('earned', 'held'), ('earned', 'approved'), ('earned', 'adjusted'),
                 ('held', 'earned'), ('held', 'reversed'), ('approved', 'exported'),
                 ('exported', 'reconciled'), ('exported', 'adjusted'))
        for start, target in edges:
            self._set_state(earning, start)
            earning.write({'state': target})
            self.assertEqual(earning.state, target, '%s -> %s' % (start, target))


@tagged('post_install', '-at_install')
class TestPartialPaymentAcceptance(LedgerCommon):
    """Requirements: FR-SAP-0031. Scenario: SC-SAP-0031-1."""

    def _paid_invoice_plan(self):
        self._periods()
        return self._plan('sales_rep', [self._flat(5.0)], milestone='inv_paid', basis='paid',
                          staged_release=True, budget_amount=BUDGET)

    def _invoice(self, price=2000.0):
        product = self._product('Staged item', price)
        order = self._sale_order(self.rep_user, [(product, 1, price, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        return invoice

    def _pay(self, invoice, amount):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': amount})._create_payments()
        self.env.flush_all()
        self._run()

    def test_partial_payment_earns_the_paid_share_and_leaves_the_rest_pending(self):
        self._paid_invoice_plan()
        invoice = self._invoice()
        self._pay(invoice, 800.0)
        earnings = self._earnings(self.ben)
        self.assertEqual(sum(earnings.filtered(lambda e: e.state == 'earned').mapped('amount')), 40.0)
        self.assertEqual(sum(earnings.filtered(lambda e: e.state == 'pending').mapped('amount')), 60.0)

    def test_nothing_is_earned_before_any_payment(self):
        self._paid_invoice_plan()
        self._invoice()
        self._run()
        self.assertFalse(self._earnings(self.ben).filtered(lambda e: e.state == 'earned'))

    def test_full_payment_earns_the_whole_commission_once(self):
        self._paid_invoice_plan()
        invoice = self._invoice()
        self._pay(invoice, 800.0)
        self._pay(invoice, 1200.0)
        earnings = self._earnings(self.ben)
        self.assertEqual(sum(earnings.filtered(lambda e: e.state == 'earned').mapped('amount')), 100.0)
        self.assertFalse(earnings.filtered(lambda e: e.state == 'pending' and e.amount))

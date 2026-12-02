"""Own tests of the flat and tiered earnings and of the staged release.

Requirements: FR-SAP-0012, FR-SAP-0031, FR-SAP-0040, BR-SAP-0002
"""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from odoo import Command
from odoo.tests import tagged

from ..common_m2 import M2Common, service

BUDGET = 1000000.0


@tagged('post_install', '-at_install')
class TestEarningFlatTiered(M2Common):
    """Requirements: FR-SAP-0012, FR-SAP-0031, FR-SAP-0040."""

    def _pos(self, price, day='2026-12-02'):
        return self._pos_order(self.anna, [(self._product('Own item %s' % price, price), 1, 0.0)], day=day)

    def _cashier_plan(self, rules):
        self._periods()
        return self._plan('cashier', rules, milestone='pos_paid', basis='order_amount', budget_amount=BUDGET)

    def test_flat_rule_stores_the_calculation_snapshot(self):
        """Requirements: FR-SAP-0012, FR-SAP-0040."""
        self._cashier_plan([self._flat(2.0)])
        order = self._pos(1234.56)
        self._process('pos_paid', order, '2026-12-02')
        earning = self._earnings(self.anna)
        self.assertEqual((earning.eligible_base, earning.rate, earning.amount), (1234.56, 2.0, 24.69))
        self.assertEqual((earning.calculated_amount, earning.capped_amount), (24.69, 0.0))
        self.assertEqual(earning.pos_order_id, order)
        self.assertEqual(earning.conversion_rate, 1.0)
        self.assertIn('24.69', earning.formula)
        self.assertEqual(earning.credit_id.employee_id, self.anna)

    def test_tier_edge_belongs_to_the_higher_band(self):
        """Requirements: FR-SAP-0012: exactly 80% earns the band that starts at 80%."""
        rule = dict(name='Tiers', rule_type='tiered', amount_mode='percent', tier_ids=[
            Command.create({'from_percent': 0.0, 'to_percent': 80.0, 'rate_percent': 1.0}),
            Command.create({'from_percent': 80.0, 'to_percent': 0.0, 'rate_percent': 2.0})])
        version = self._cashier_plan([rule])
        _target, assignment = self._target(self.anna, version, 10000.0, date(2026, 12, 1), date(2026, 12, 31))
        self.env.cr.execute('UPDATE incentive_target_assignment SET actual_amount = 8000 WHERE id = %s', (assignment.id,))
        assignment.invalidate_recordset()
        self._process('pos_paid', self._pos(1000.0), '2026-12-02')
        self.assertEqual(self._earnings(self.anna).amount, 20.0)

    def test_two_lines_are_two_earnings(self):
        """Requirements: BR-SAP-0002: one earning per source line."""
        self._cashier_plan([self._flat(10.0)])
        order = self._pos_order(self.anna, [
            (self._product('Line one', 100.0), 1, 0.0), (self._product('Line two', 50.0), 1, 0.0)])
        self._process('pos_paid', order, '2026-12-02')
        self.assertEqual(sorted(self._earnings(self.anna).mapped('amount')), [5.0, 10.0])

    def test_second_partial_payment_replaces_the_pending_rest(self):
        """Requirements: FR-SAP-0031: 800.00 then 400.00 of 2000.00 at 5% earns 60.00 and leaves 40.00 pending."""
        self._periods()
        self._plan('sales_rep', [self._flat(5.0)], milestone='inv_paid', basis='paid', staged_release=True,
                   budget_amount=BUDGET)
        order = self._sale_order(self.rep_user, [(self._product('Staged', 2000.0), 1, 2000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        for amount in (800.0, 400.0):
            self.env['account.payment.register'].with_context(
                active_model='account.move', active_ids=invoice.ids).create({'amount': amount})._create_payments()
            self.env.flush_all()
            self._run()
        earnings = self._earnings(self.ben)
        self.assertEqual(sum(earnings.filtered(lambda e: e.state == 'earned').mapped('amount')), 60.0)
        self.assertEqual(sum(earnings.filtered(lambda e: e.state == 'pending').mapped('amount')), 40.0)

    def _staged_invoice(self, price=2000.0, **terms):
        self._periods()
        self._plan('sales_rep', [self._flat(5.0)], staged_release=True, budget_amount=BUDGET, **terms)
        order = self._sale_order(self.rep_user, [(self._product('Step %s' % price, price), 1, price, 0.0, 0.0)],
                                 confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        return invoice

    def _pay(self, invoice, amount):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': amount})._create_payments()
        self.env.flush_all()
        self._run()

    def test_each_payment_step_is_one_earning_and_a_replay_adds_nothing(self):
        """Requirements: BR-SAP-0002, FR-SAP-0031, FR-SAP-0041: 800.00 then 700.00 paid of 2000.00 at 5%."""
        invoice = self._staged_invoice(milestone='inv_paid', basis='paid')
        self._pay(invoice, 800.0)
        first_rest = self._earnings(self.ben).filtered(lambda e: e.state == 'pending')
        self.assertEqual((first_rest.amount, sum(self._earnings(self.ben).filtered(lambda e: e.state == 'earned').mapped('amount'))),
                         (60.0, 40.0))
        self._pay(invoice, 700.0)
        earnings = self._earnings(self.ben)
        self.assertEqual(first_rest.state, 'reversed')
        self.assertEqual(sorted(earnings.filtered(lambda e: e.state == 'earned').mapped('amount')), [35.0, 40.0])
        self.assertEqual(earnings.filtered(lambda e: e.state == 'pending').mapped('amount'), [25.0])
        count = self.env['incentive.earning'].search_count([])
        self.env.cr.execute("UPDATE incentive_source_event SET state = 'pending'")
        self._run()
        self.assertEqual(self.env['incentive.earning'].search_count([]), count)

    def test_invoice_posted_with_a_paid_basis_earns_nothing_until_paid(self):
        """Requirements: FR-SAP-0031: the basis 'paid' takes its state from the invoice's payment data only."""
        self._periods()
        self._plan('sales_rep', [self._flat(5.0)], milestone='inv_posted', basis='paid', budget_amount=BUDGET)
        order = self._sale_order(self.rep_user, [(self._product('Posted', 1000.0), 1, 1000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self.env.flush_all()
        self._run()
        self.assertFalse(self._earnings(self.ben))

    def test_invoiced_basis_earns_nothing_on_an_order_confirmation(self):
        """Requirements: FR-SAP-0031: invoiced revenue exists only on an invoice."""
        self._periods()
        self._plan('sales_rep', [self._flat(5.0)], milestone='so_confirmed', basis='invoiced', budget_amount=BUDGET)
        self._sale_order(self.rep_user, [(self._product('Not invoiced', 1000.0), 1, 1000.0, 0.0, 0.0)], confirm=True)
        self.env.flush_all()
        self._run()
        self.assertFalse(self._earnings(self.ben))

    def test_one_employee_in_two_roles_earns_once_on_the_summed_share(self):
        """Requirements: BR-SAP-0002, FR-SAP-0040: 30% and 20% of one employee are one participant of 50%."""
        sales = service('engine.sales')
        rows = [SimpleNamespace(employee_id=self.ben, role_id='originator', pos_config_id='store', share_percent=30.0),
                SimpleNamespace(employee_id=self.ben, role_id='closer', pos_config_id='store', share_percent=20.0),
                SimpleNamespace(employee_id=self.anna, role_id='closer', pos_config_id='store', share_percent=50.0)]
        people = {person.employee_id: person for person in sales._per_employee(rows)}
        self.assertEqual((len(people), people[self.ben].share_percent, people[self.ben].role_id),
                         (2, 50.0, 'originator'))

    def test_the_stored_rate_gives_back_the_stored_base(self):
        """Requirements: FR-SAP-0040: the applied rate is the 6-decimal rate the ledger stores."""
        sales = service('engine.sales')
        usd = self.env.ref('base.USD')
        eur = self.env.ref('base.EUR')
        self.env['res.currency.rate'].create([
            {'currency_id': currency.id, 'rate': 1.0, 'name': '2026-01-01', 'company_id': self.company.id}
            for currency in (usd, eur) if currency != self.company.currency_id])
        with patch.object(type(usd), '_get_conversion_rate', return_value=1 / 1.087):
            rate = sales.conversion_rate(self.env, usd, eur, self.company, date(2026, 12, 2))
        self.assertEqual(rate, Decimal('0.919963'))

    def test_unpaid_invoice_without_staged_release_earns_nothing(self):
        """Requirements: FR-SAP-0031: without staged release the commission waits for full payment."""
        self._periods()
        self._plan('sales_rep', [self._flat(5.0)], milestone='inv_paid', basis='paid', budget_amount=BUDGET)
        order = self._sale_order(self.rep_user, [(self._product('Whole', 1000.0), 1, 1000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': 400.0})._create_payments()
        self.env.flush_all()
        self._run()
        self.assertFalse(self._earnings(self.ben))

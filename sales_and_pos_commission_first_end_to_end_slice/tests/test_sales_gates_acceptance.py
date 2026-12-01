"""Acceptance tests of EMPTY-37 (quotation estimate, sales gates with holdback, repeat-order schedule).

Requirements: FR-SAP-0032, FR-SAP-0033, FR-SAP-0035
Scenarios: SC-SAP-0032-1, SC-SAP-0033-1, SC-SAP-0035-1

Names the design leaves open (decided here, in the module note): a quotation's estimate is recomputed
on create and on a change of its lines, with no explicit call; hold reasons low_margin,
exceptional_discount (the sales discount gate uses the same key as the POS one) and overdue_customer;
a sales manager releases a hold with hold.action_release(reason); the hold's detail text reads
'margin below 15%'. The sales order's 'Estimate' block is a view step the build covers.
"""
from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common_engine import EngineCommon


class SalesCommon(EngineCommon):

    def _sales_plan(self, rules=None, **terms):
        self._periods()
        rules = [self._flat(2.0)] if rules is None else rules
        return self._plan('sales_rep', rules, milestone='so_confirmed', basis='order_amount', **terms)

    def _confirmed(self, price=1000.0, cost=0.0, discount=0.0, partner=None, day='2026-12-02', user=None):
        product = self._product('Sale item %s %s' % (price, cost), price)
        order = self._sale_order(user or self.rep_user, [(product, 1, price, discount, cost)],
                                 partner=partner, day=day, confirm=True)
        with freeze_time(day):
            self._process('so_confirmed', order, day)
        return order


@tagged('post_install', '-at_install')
class TestEstimateAcceptance(SalesCommon):
    """Requirements: FR-SAP-0032. Scenario: SC-SAP-0032-1."""

    def _quotation(self, price=1000.0):
        self._sales_plan()
        product = self._product('Estimate item', 1000.0)
        return self._sale_order(self.rep_user, [(product, 1, price, 0.0, 0.0)]), product

    def test_estimate_follows_the_quotation_and_earned_stays_zero(self):
        order, product = self._quotation()
        estimates = order.incentive_estimate_ids
        self.assertEqual(sum(estimates.mapped('amount')), 20.0)
        self.assertEqual(estimates.employee_id, self.ben)
        order.write({'order_line': [Command.update(order.order_line.id, {'price_unit': 1500.0})]})
        self.assertEqual(sum(order.incentive_estimate_ids.mapped('amount')), 30.0)
        self.assertEqual(order.incentive_earned_total, 0.0)

    def test_estimate_is_never_an_earning(self):
        order, product = self._quotation()
        self.assertTrue(order.incentive_estimate_ids)
        self.assertFalse(self.env['incentive.earning'].search([('sale_order_id', '=', order.id)]))

    def test_confirmed_order_replaces_its_estimate_by_the_real_earning(self):
        order, product = self._quotation()
        order.action_confirm()
        self._process('so_confirmed', order, '2026-12-02')
        self.assertFalse(order.incentive_estimate_ids, 'the estimate goes when the order is confirmed')
        earning = self.env['incentive.earning'].search([('sale_order_id', '=', order.id)])
        self.assertEqual(sum(earning.mapped('amount')), 20.0)

    def test_rep_reads_the_estimates_of_own_orders_only(self):
        order, product = self._quotation()
        own = self.env['incentive.estimate'].with_user(self.rep_user).search([('sale_order_id', '=', order.id)])
        self.assertTrue(own)
        other = self.env['incentive.estimate'].with_user(self.rep2_user).search([('sale_order_id', '=', order.id)])
        self.assertFalse(other)
        with self.assertRaises(AccessError):
            own.with_user(self.rep2_user).read(['amount'])


@tagged('post_install', '-at_install')
class TestSalesGatesAcceptance(SalesCommon):
    """Requirements: FR-SAP-0033. Scenario: SC-SAP-0033-1."""

    def _holds(self, order):
        return self.env['incentive.earning'].search([('sale_order_id', '=', order.id)]).hold_ids

    def test_low_margin_is_held_with_its_reason(self):
        self._sales_plan(min_margin_percent=15.0)
        order = self._confirmed(price=1000.0, cost=900.0)       # margin 10%
        earning = self.env['incentive.earning'].search([('sale_order_id', '=', order.id)])
        self.assertEqual(earning.state, 'held')
        hold = earning.hold_ids
        self.assertEqual(hold.reason, 'low_margin')
        self.assertIn('margin below 15%', hold.detail.lower())

    def test_margin_at_the_minimum_is_not_held_and_just_below_is_held(self):
        self._sales_plan(min_margin_percent=15.0)
        at_min = self._confirmed(price=1000.0, cost=850.0)      # margin exactly 15%
        below = self._confirmed(price=1000.0, cost=851.0, day='2026-12-03')  # 14.9%
        self.assertFalse(self._holds(at_min))
        self.assertEqual(self._holds(below).reason, 'low_margin')

    def test_discount_above_the_plan_maximum_is_held_at_the_maximum_it_is_not(self):
        self._sales_plan(max_discount_percent=10.0)
        at_max = self._confirmed(price=1000.0, discount=10.0)
        above = self._confirmed(price=1000.0, discount=12.0, day='2026-12-03')
        self.assertFalse(self._holds(at_max))
        self.assertEqual(self._holds(above).reason, 'exceptional_discount')

    def _invoice(self, partner, due):
        account = self.company_data['default_account_revenue']
        move = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id, 'invoice_date': due, 'invoice_date_due': due,
            'invoice_line_ids': [Command.create({'name': 'Old', 'quantity': 1, 'price_unit': 100.0,
                                                  'account_id': account.id, 'tax_ids': [Command.clear()]})]})
        move.action_post()
        return move

    def test_customer_with_an_old_overdue_invoice_is_held(self):
        self._sales_plan(overdue_days=30)
        self._invoice(self.customer, date(2026, 10, 1))        # 62 days overdue on 2026-12-02
        order = self._confirmed(partner=self.customer)
        self.assertEqual(self._holds(order).reason, 'overdue_customer')

    def test_recently_overdue_invoice_does_not_hold(self):
        self._sales_plan(overdue_days=30)
        self._invoice(self.customer, date(2026, 11, 20))       # 12 days overdue
        order = self._confirmed(partner=self.customer)
        self.assertFalse(self._holds(order))

    def _held_order(self):
        self._sales_plan(min_margin_percent=15.0)
        order = self._confirmed(price=1000.0, cost=900.0)
        return order, self.env['incentive.earning'].search([('sale_order_id', '=', order.id)])

    def test_manager_releases_with_a_reason(self):
        order, earning = self._held_order()
        earning.hold_ids.with_user(self.mgr).action_release('Margin agreed with the director')
        self.assertEqual(earning.hold_ids.state, 'cleared')
        self.assertEqual(earning.state, 'earned')

    def test_release_without_a_reason_is_refused(self):
        order, earning = self._held_order()
        with self.assertRaises(UserError):
            earning.hold_ids.with_user(self.mgr).action_release('')
        self.assertEqual(earning.state, 'held')

    def test_release_by_a_non_manager_is_refused(self):
        order, earning = self._held_order()
        with self.assertRaises((AccessError, UserError)):
            earning.hold_ids.with_user(self.rep_user).action_release('I would like it')
        self.assertEqual(earning.state, 'held')


@tagged('post_install', '-at_install')
class TestRepeatOrderAcceptance(SalesCommon):
    """Requirements: FR-SAP-0035. Scenario: SC-SAP-0035-1.

    The plan has a repeat schedule of 1% for 12 months and no other rule, so only repeat orders pay.
    """

    def _setup(self):
        self._sales_plan(rules=[], repeat_months=12, repeat_rate_percent=1.0)
        self._confirmed(price=2000.0, partner=self.customer, day='2026-01-10', user=self.rep_user)

    def _repeat(self, day, partner, user):
        return self._confirmed(price=500.0, partner=partner, day=day, user=user)

    def test_month_five_repeat_pays_the_original_salesperson(self):
        self._setup()
        order = self._repeat('2026-05-15', self.customer, self.rep2_user)
        earnings = self.env['incentive.earning'].search([('sale_order_id', '=', order.id)])
        self.assertEqual(earnings.employee_id, self.ben, 'the original salesperson, not the new one')
        self.assertEqual(sum(earnings.mapped('amount')), 5.0)

    def test_repeat_after_the_schedule_pays_nothing(self):
        self._setup()
        order = self._repeat('2027-02-15', self.customer, self.rep2_user)        # month 13
        self.assertFalse(self.env['incentive.earning'].search([('sale_order_id', '=', order.id)]))

    def test_other_customer_is_not_a_repeat(self):
        self._setup()
        order = self._repeat('2026-05-15', self.customer2, self.rep2_user)
        self.assertFalse(self.env['incentive.earning'].search([('sale_order_id', '=', order.id)]))

"""Acceptance tests of EMPTY-36 (POS cashier incentives: measures, exclusions, exceptions, gates, late sync).

Requirements: FR-SAP-0026, FR-SAP-0027, FR-SAP-0028, FR-SAP-0029, FR-SAP-0030
Scenarios: SC-SAP-0026-1, SC-SAP-0027-1, SC-SAP-0028-1, SC-SAP-0029-1, SC-SAP-0030-1

Names the design leaves open (decided here, in the module note):
- services.engine.pos.cashier_measures(env, employee, period) -> dict with keys eligible_net_sales,
  transactions, units_per_basket, average_basket (also attachment_rate, loyalty_enrollments,
  service_attachment_rate);
- incentive.hold reason keys: exceptional_discount, manual_price, cash_gate; buttons on a hold:
  action_clear(), action_exclude(), action_waive(reason);
- services.engine.pos_handlers.session_cash_difference(session) -> Decimal reads the session's cash
  difference (the design names no native field); apply_session_gate(env, session) holds the store's
  pool earnings of that session when the difference is above the version's max_cash_difference.
  The test patches the first and calls the second.
- the pos.config flag is incentive_is_training (the design name; the task text says is_training).
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common_engine import EngineCommon, service


class PosCommon(EngineCommon):

    def _cashier_plan(self, **terms):
        self._periods()
        return self._plan('cashier', [self._flat(2.0)], milestone='pos_paid', basis='order_amount', **terms)

    def _paid(self, qty=1, price=100.0, discount=0.0, day='2026-12-02', config=None):
        product = self._product('Pos item %s' % price, price)
        order = self._pos_order(self.anna, [(product, qty, discount)], day=day, config=config)
        self._process('pos_paid', order, day)
        return order


@tagged('post_install', '-at_install')
class TestPosMeasuresAcceptance(PosCommon):
    """Requirements: FR-SAP-0026. Scenario: SC-SAP-0026-1."""

    def test_basket_measures(self):
        self._cashier_plan()
        for qty, price in ((2, 50.0), (3, 30.0), (2, 60.0), (3, 30.0)):   # 4 orders, 10 units, 400.00
            self._paid(qty=qty, price=price)
        measures = service('engine.pos').cashier_measures(self.env, self.anna, self._period(2026, 12))
        self.assertEqual(measures['transactions'], 4)
        self.assertEqual(Decimal(str(measures['units_per_basket'])), Decimal('2.5'))
        self.assertEqual(Decimal(str(measures['average_basket'])), Decimal('100'))
        self.assertEqual(Decimal(str(measures['eligible_net_sales'])), Decimal('400'))

    def test_fully_refunded_order_is_not_counted(self):
        self._cashier_plan()
        self._paid(qty=1, price=100.0)
        product = self._product('Refunded item', 50.0)
        order = self._pos_order(self.anna, [(product, 1, 0.0)], day='2026-12-03', refund=True)
        self._process('pos_paid', order, '2026-12-03')
        measures = service('engine.pos').cashier_measures(self.env, self.anna, self._period(2026, 12))
        self.assertEqual(measures['transactions'], 1, 'the refunded order and its refund are left out')
        self.assertAlmostEqual(float(measures['eligible_net_sales']), 100.0, places=2)


@tagged('post_install', '-at_install')
class TestPosExclusionAcceptance(PosCommon):
    """Requirements: FR-SAP-0027. Scenario: SC-SAP-0027-1."""

    def test_training_till_earns_nothing_and_counts_toward_no_credit(self):
        """The attainment half of the scenario is tested in test_attainment_acceptance.py (a later task)."""
        self._cashier_plan()
        self.config.incentive_is_training = True
        order = self._paid(price=200.0)
        self.assertFalse(self._earnings(self.anna), 'no earning')
        credits = self.env['incentive.credit'].search([('pos_order_id', '=', order.id)])
        self.assertTrue(all(c.excluded_reason == 'training' for c in credits), 'no credit counts')

    def test_normal_till_control_earns(self):
        self._cashier_plan()
        self._paid(price=200.0)
        self.assertEqual(sum(self._earnings(self.anna).mapped('amount')), 4.0)


@tagged('post_install', '-at_install')
class TestPosExceptionsAcceptance(PosCommon):
    """Requirements: FR-SAP-0028. Scenario: SC-SAP-0028-1."""

    def _held(self):
        self._cashier_plan(exception_discount_percent=20.0)
        self._paid(qty=1, price=100.0, discount=35.0)
        earning = self._earnings(self.anna)
        hold = earning.hold_ids
        return earning, hold

    def test_big_discount_is_held_with_its_flag(self):
        earning, hold = self._held()
        self.assertEqual(earning.state, 'held')
        self.assertEqual(hold.reason, 'exceptional_discount')
        self.assertEqual(hold.state, 'open')

    def test_discount_at_the_limit_is_not_held(self):
        self._cashier_plan(exception_discount_percent=20.0)
        self._paid(qty=1, price=100.0, discount=20.0)
        earning = self._earnings(self.anna)
        self.assertTrue(earning and earning.state != 'held')
        self.assertFalse(earning.hold_ids)

    def test_discount_just_above_the_limit_is_held(self):
        self._cashier_plan(exception_discount_percent=20.0)
        self._paid(qty=1, price=100.0, discount=20.5)
        self.assertEqual(self._earnings(self.anna).state, 'held')

    def test_supervisor_clears_and_the_earning_is_earned(self):
        earning, hold = self._held()
        hold.with_user(self.sup).action_clear()
        self.assertEqual(hold.state, 'cleared')
        self.assertEqual(hold.resolved_by_id, self.sup)
        self.assertEqual(earning.state, 'earned')

    def test_supervisor_excludes_and_the_earning_is_reversed(self):
        earning, hold = self._held()
        hold.with_user(self.sup).action_exclude()
        self.assertEqual(hold.state, 'excluded')
        self.assertNotEqual(earning.state, 'earned')

    def test_cashier_cannot_clear(self):
        earning, hold = self._held()
        with self.assertRaises((AccessError, UserError)):
            hold.with_user(self.cashier_user).action_clear()
        self.assertEqual(earning.state, 'held')

    def test_supervisor_of_another_store_cannot_clear(self):
        earning, hold = self._held()
        with self.assertRaises((AccessError, UserError)):
            hold.with_user(self.sup_other).action_clear()
        self.assertEqual(earning.state, 'held')

    def test_manual_price_change_is_held(self):
        self._cashier_plan()
        product = self._product('Manual price item', 100.0)
        order = self._pos_order(self.anna, [(product, 1, 0.0)])
        order.lines.write({'price_unit': 70.0})
        self._process('pos_paid', order, '2026-12-02')
        earning = self._earnings(self.anna)
        self.assertEqual(earning.state, 'held')
        self.assertEqual(earning.hold_ids.reason, 'manual_price')


@tagged('post_install', '-at_install')
class TestPosLateSyncAcceptance(PosCommon):
    """Requirements: FR-SAP-0029. Scenario: SC-SAP-0029-1."""

    def test_offline_order_after_close_lands_in_the_next_open_period(self):
        self._cashier_plan()
        november, december = self._period(2026, 11), self._period(2026, 12)
        self._set_period_state(november, 'locked')
        product = self._product('Offline item', 100.0)
        order = self._pos_order(self.anna, [(product, 1, 0.0)], day='2026-11-30')
        with freeze_time('2026-12-03'):
            self._process('pos_paid', order, '2026-11-30')
        earning = self._earnings(self.anna)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.period_id, december)
        self.assertTrue(earning.is_late)
        self.assertEqual(earning.original_period_id, november)
        self.assertEqual(earning.pos_order_id, order)
        self.assertEqual(earning.date, date(2026, 11, 30), 'it keeps the original date')
        self.assertFalse(self.env['incentive.earning'].search([('period_id', '=', november.id)]),
                         'November is unchanged')

    def test_order_in_an_open_period_is_not_late(self):
        self._cashier_plan()
        order = self._paid(day='2026-12-02')
        earning = self._earnings(self.anna)
        self.assertFalse(earning.is_late)
        self.assertEqual(earning.period_id, self._period(2026, 12))


@tagged('post_install', '-at_install')
class TestPosGateAcceptance(PosCommon):
    """Requirements: FR-SAP-0030. Scenario: SC-SAP-0030-1 (the cash difference gate).

    The store's pool earning is made directly here: pool distribution belongs to a later task.
    """

    def _pool_earning(self, version):
        rule = version.rule_ids[:1]
        period = self._period(2026, 12)
        session = self.config.current_session_id or self.config.open_ui() or self.config.current_session_id
        earning = self.env['incentive.earning'].create({
            'earning_key': 'test-pool-gate-%s' % session.id, 'company_id': self.company.id,
            'employee_id': self.anna.id, 'plan_id': version.plan_id.id, 'version_id': version.id,
            'rule_id': rule.id, 'earning_kind': 'pool', 'amount': 100.0, 'calculated_amount': 100.0,
            'currency_id': self.currency.id, 'state': 'earned', 'date': date(2026, 12, 2),
            'period_id': period.id, 'pos_config_id': self.config.id})
        return session, earning

    def _gated(self, difference):
        version = self._cashier_plan(max_cash_difference=20.0)
        session, earning = self._pool_earning(version)
        handlers = service('engine.pos_handlers')
        with patch.object(handlers, 'session_cash_difference', return_value=Decimal(difference)):
            handlers.apply_session_gate(self.env, session)
        return earning

    def test_difference_above_the_gate_holds_the_store_pool(self):
        earning = self._gated('35.00')
        self.assertEqual(earning.state, 'held')
        self.assertEqual(earning.hold_ids.reason, 'cash_gate')

    def test_difference_at_the_gate_does_not_hold(self):
        earning = self._gated('20.00')
        self.assertEqual(earning.state, 'earned')

    def test_supervisor_waiver_needs_a_reason_and_releases(self):
        earning = self._gated('35.00')
        hold = earning.hold_ids
        with self.assertRaises(UserError):
            hold.with_user(self.sup).action_waive('')
        hold.with_user(self.sup).action_waive('Till recount confirmed by the store manager')
        self.assertEqual(hold.state, 'waived')
        self.assertEqual(earning.state, 'earned')

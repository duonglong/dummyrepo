"""Acceptance tests of EMPTY-35 (remaining rule types in the engine, the reproduce check).

Requirements: FR-SAP-0013, FR-SAP-0014, FR-SAP-0015, FR-SAP-0016 (deterministic order), FR-SAP-0043
Scenarios: SC-SAP-0013-1, SC-SAP-0014-1, SC-SAP-0015-1, SC-SAP-0043-1

Names the design leaves open (decided here, in the module note): the engine is driven through the
published services engine.ingest.record_event(env, type, record, date) and
engine.run.process_pending(env, company) / final_calculation(env, period); the reproduce check is
services.engine.reproduce.reproduce(env, earnings) -> list of differences with earning_id, stored,
recomputed (the task names that file). Targets are published with incentive.target.action_publish().
The 'Reproduce check' button of the earnings list is a view step the build covers.
"""
from datetime import date

from odoo.tests import tagged

from .common_engine import EngineCommon, service


class RulesCommon(EngineCommon):

    def _order(self, price, qty=1, day='2026-12-02', cost=0.0, discount=0.0):
        product = self._product('Item %s %s' % (price, cost), price, cost)
        order = self._pos_order(self.anna, [(product, qty, discount)], day=day)
        self._process('pos_paid', order, day)
        return order


@tagged('post_install', '-at_install')
class TestBonusAndAcceleratorAcceptance(RulesCommon):
    """Requirements: FR-SAP-0013. Scenario: SC-SAP-0013-1 (bonus once; accelerator after the milestone only)."""

    def test_fixed_bonus_earned_once_for_the_month(self):
        self._periods()
        version = self._plan('cashier', [dict(
            name='Bonus', rule_type='fixed_bonus', amount_mode='fixed', fixed_amount=300.0,
            milestone_percent=100.0)], milestone='pos_paid', basis='order_amount')
        self._target(self.anna, version, 2000.0, date(2026, 12, 1), date(2026, 12, 31))
        self._order(2000.0, day='2026-12-20')   # attainment 100% on day 20
        self._order(400.0, day='2026-12-28')    # attainment 120% on day 28
        self._run()
        bonus = self._earnings(self.anna, earning_kind='bonus')
        self.assertEqual(len(bonus), 1, 'exactly one bonus earning exists for the month')
        self.assertEqual(bonus.amount, 300.0)
        self.assertEqual(bonus.earning_key, 'period:%d:bonus:%d:%d' % (
            bonus.period_id.id, version.rule_ids.id, self.anna.id))

    def test_fixed_bonus_not_earned_below_the_milestone(self):
        self._periods()
        version = self._plan('cashier', [dict(
            name='Bonus', rule_type='fixed_bonus', amount_mode='fixed', fixed_amount=300.0,
            milestone_percent=100.0)], milestone='pos_paid', basis='order_amount')
        self._target(self.anna, version, 2000.0, date(2026, 12, 1), date(2026, 12, 31))
        self._order(1999.0, day='2026-12-20')   # just below 100%
        self.assertFalse(self._earnings(self.anna, earning_kind='bonus'))
        self._order(1.0, day='2026-12-21')      # exactly 100%
        self.assertEqual(len(self._earnings(self.anna, earning_kind='bonus')), 1)

    def test_accelerator_adds_its_rate_only_after_the_milestone(self):
        self._periods()
        version = self._plan('cashier', [
            self._flat(2.0),
            dict(name='Accelerator', rule_type='accelerator', amount_mode='percent',
                 rate_percent=0.5, milestone_percent=110.0)], milestone='pos_paid', basis='order_amount')
        self._target(self.anna, version, 1000.0, date(2026, 12, 1), date(2026, 12, 31))
        first = self._order(1000.0, day='2026-12-03')   # 100%
        self._order(100.0, day='2026-12-04')            # 110%
        last = self._order(100.0, day='2026-12-05')     # 120%, after the milestone
        accel = self._earnings(self.anna).filtered(lambda e: e.rule_id.rule_type == 'accelerator')
        self.assertFalse(accel.filtered(lambda e: e.pos_order_id == first),
                         'a transaction counted before the milestone earns no accelerator')
        on_last = accel.filtered(lambda e: e.pos_order_id == last)
        self.assertEqual(sum(on_last.mapped('amount')), 0.5, '0.5% of 100.00 after the milestone')


@tagged('post_install', '-at_install')
class TestSpiffMarginAcceptance(RulesCommon):
    """Requirements: FR-SAP-0014. Scenario: SC-SAP-0014-1."""

    def test_margin_above_floor_earns_ten(self):
        self._periods()
        self._plan('cashier', [dict(
            name='Margin', rule_type='margin', amount_mode='percent', rate_percent=10.0,
            margin_floor_percent=20.0)], milestone='pos_paid', basis='order_amount')
        self._order(1000.0, cost=700.0)
        earning = self._earnings(self.anna)
        self.assertEqual(len(earning), 1)
        self.assertEqual(earning.eligible_base, 100.0, 'margin 300.00 less the 20% floor of 200.00')
        self.assertEqual(earning.amount, 10.0)

    def test_margin_at_or_below_the_floor_earns_nothing(self):
        self._periods()
        self._plan('cashier', [dict(
            name='Margin', rule_type='margin', amount_mode='percent', rate_percent=10.0,
            margin_floor_percent=20.0)], milestone='pos_paid', basis='order_amount')
        self._order(1000.0, cost=800.0)         # margin exactly at the floor
        self._order(1000.0, cost=900.0)         # margin below the floor
        self.assertEqual(sum(self._earnings(self.anna).mapped('amount')), 0.0)

    def test_spiff_pays_a_fixed_amount_per_unit(self):
        self._periods()
        self._plan('cashier', [dict(
            name='Spiff', rule_type='spiff', amount_mode='fixed', fixed_amount=5.0)],
            milestone='pos_paid', basis='order_amount')
        self._order(100.0, qty=3)
        self.assertEqual(sum(self._earnings(self.anna).mapped('amount')), 15.0, '3 units x 5.00')


@tagged('post_install', '-at_install')
class TestPeriodCapsAcceptance(RulesCommon):
    """Requirements: FR-SAP-0015. Scenario: SC-SAP-0015-1 (cap, threshold, recoverable draw)."""

    def test_cap_limits_the_payable_amount_and_records_the_excess(self):
        self._periods()
        self._plan('cashier', [self._flat(12.5)], milestone='pos_paid', basis='order_amount',
                   cap_amount=1000.0)
        self._order(10000.0)
        earning = self._earnings(self.anna)
        self.assertEqual(earning.calculated_amount, 1250.0)
        self.assertEqual(earning.amount, 1000.0)
        self.assertEqual(earning.capped_amount, 250.0)

    def test_below_the_cap_nothing_is_capped(self):
        self._periods()
        self._plan('cashier', [self._flat(12.5)], milestone='pos_paid', basis='order_amount',
                   cap_amount=1000.0)
        self._order(8000.0)                     # exactly 1000.00: at the cap
        earning = self._earnings(self.anna)
        self.assertEqual((earning.amount, earning.capped_amount), (1000.0, 0.0))

    def test_threshold_earns_nothing_below_it_and_pays_at_it(self):
        self._periods()
        version = self._plan('cashier', [self._flat(2.0)], milestone='pos_paid', basis='order_amount',
                             threshold_percent=80.0)
        self._target(self.anna, version, 1000.0, date(2026, 12, 1), date(2026, 12, 31))
        self._order(799.0, day='2026-12-05')    # below 80%
        december = self._period(2026, 12)
        service('engine.run').final_calculation(self.env, december)
        self.assertEqual(sum(self._earnings(self.anna).filtered(
            lambda e: e.state not in ('pending',)).mapped('amount')), 0.0,
            'below the threshold nothing is earned')
        self._order(1.0, day='2026-12-06')      # exactly 80%
        service('engine.run').final_calculation(self.env, december)
        self.assertEqual(sum(self._earnings(self.anna).mapped('amount')), 16.0,
                         'at the threshold the earnings of 800.00 at 2% are paid')

    def test_recoverable_draw_tops_up_january_to_the_guarantee(self):
        """The January half of the draw scenario; the recovery from February is tested in
        test_draw_recovery_acceptance.py, because the recovery balance is built by a later task."""
        self._periods()
        self._plan('cashier', [self._flat(3.0)], milestone='pos_paid', basis='order_amount',
                   guarantee_amount=500.0, guarantee_recoverable=True)
        self._order(10000.0, day='2026-01-15')  # 300.00 earned in January
        january = self._period(2026, 1)
        service('engine.run').final_calculation(self.env, january)
        jan = self._earnings(self.anna).filtered(lambda e: e.period_id == january)
        self.assertEqual(sum(jan.mapped('amount')), 500.0, 'January pays the guaranteed 500.00')
        self.assertEqual(sum(jan.filtered(lambda e: e.earning_kind == 'guarantee').mapped('amount')), 200.0)

    def test_guarantee_not_needed_when_earnings_reach_it(self):
        self._periods()
        self._plan('cashier', [self._flat(3.0)], milestone='pos_paid', basis='order_amount',
                   guarantee_amount=500.0, guarantee_recoverable=True)
        self._order(20000.0, day='2026-01-15')  # 600.00 earned, above the guarantee
        service('engine.run').final_calculation(self.env, self._period(2026, 1))
        self.assertFalse(self._earnings(self.anna, earning_kind='guarantee'))


@tagged('post_install', '-at_install')
class TestRuleOrderAcceptance(RulesCommon):
    """Requirements: FR-SAP-0016 (ascending priority then rule id, same result on every run)."""

    def test_same_stacking_group_pays_the_lowest_priority_then_lowest_id(self):
        self._periods()
        version = self._plan('cashier', [
            self._flat(1.0, name='B first', priority=10, stacking_group='g'),
            self._flat(2.0, name='A second', priority=10, stacking_group='g'),
            self._flat(3.0, name='C later', priority=20, stacking_group='g'),
        ], milestone='pos_paid', basis='order_amount')
        first_rule = version.rule_ids.sorted('id')[:1]
        self._order(1000.0)
        earnings = self._earnings(self.anna)
        self.assertEqual(earnings.rule_id, first_rule)
        self.assertEqual(earnings.amount, 10.0)

    def test_second_run_changes_nothing(self):
        self._periods()
        self._plan('cashier', [self._flat(1.0), self._flat(2.0, name='Other')],
                   milestone='pos_paid', basis='order_amount')
        self._order(1000.0)
        before = self._earnings(self.anna).mapped(lambda e: (e.id, e.rule_id.id, e.amount))
        self._run()
        self.assertEqual(self._earnings(self.anna).mapped(lambda e: (e.id, e.rule_id.id, e.amount)), before)


@tagged('post_install', '-at_install')
class TestReproduceAcceptance(RulesCommon):
    """Requirements: FR-SAP-0043. Scenario: SC-SAP-0043-1."""

    def _fifty(self):
        self._periods()
        self._plan('cashier', [self._flat(2.0)], milestone='pos_paid', basis='order_amount')
        product = self._product('Reproduce item', 100.0)
        for i in range(50):
            order = self._pos_order(self.anna, [(product, 1, 0.0)], day='2026-12-%02d' % (1 + i % 28))
            self._ingest('pos_paid', order, '2026-12-%02d' % (1 + i % 28))
        self._run()
        earnings = self._earnings(self.anna)
        self.assertEqual(len(earnings), 50)
        return earnings

    def test_all_match_and_nothing_changes(self):
        earnings = self._fifty()
        self.env.flush_all()
        self.env.cr.execute('SELECT id, write_date, amount FROM incentive_earning ORDER BY id')
        before = self.env.cr.fetchall()
        differences = service('engine.reproduce').reproduce(self.env, earnings)
        self.assertEqual(len(differences), 0, '50 matched, 0 differences')
        self.env.flush_all()
        self.env.cr.execute('SELECT id, write_date, amount FROM incentive_earning ORDER BY id')
        self.assertEqual(self.env.cr.fetchall(), before, 'the check writes nothing')

    def test_tampered_amount_is_the_only_difference(self):
        earnings = self._fifty()
        target = earnings[7]
        self.env.flush_all()
        self.env.cr.execute('UPDATE incentive_earning SET amount = amount + 1 WHERE id = %s', (target.id,))
        earnings.invalidate_recordset()
        differences = service('engine.reproduce').reproduce(self.env, earnings)
        self.assertEqual([d.earning_id for d in differences], [target.id])
        self.assertEqual(differences[0].stored - differences[0].recomputed, 1)

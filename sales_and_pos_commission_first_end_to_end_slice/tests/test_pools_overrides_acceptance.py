"""Acceptance tests of EMPTY-38 (team pools, manager overrides, budget caps).

Requirements: FR-SAP-0036, FR-SAP-0037, FR-SAP-0038
Scenarios: SC-SAP-0036-1, SC-SAP-0037-1, SC-SAP-0038-1

Names the design leaves open (decided here, in the module note):
- services.engine.pools.distribute_pool(env, rule, period) funds the rule's fixed amount and creates one
  'pool' earning per member with a confirmed contribution;
- services.engine.overrides.run_overrides(env, company, period) earns the 'override' earnings;
- incentive.pool.contribution.action_confirm() sets confirmed_by_id (the Confirm button);
- approved earnings are made here by a direct state update: the approval flow is a later task.
The Pool Hours menu is a view step the build covers.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common_engine import EngineCommon, service


class PoolCommon(EngineCommon):

    def _approve(self, earnings):
        self.env.flush_all()
        self.env.cr.execute("UPDATE incentive_earning SET state = 'approved' WHERE id IN %s", (tuple(earnings.ids),))
        earnings.invalidate_recordset()

    def _flat_order(self, employee, amount, day='2026-12-02'):
        product = self._product('Pool item %s' % amount, amount)
        order = self._pos_order(employee, [(product, 1, 0.0)], day=day)
        self._process('pos_paid', order, day)
        return order


@tagged('post_install', '-at_install')
class TestPoolAcceptance(PoolCommon):
    """Requirements: FR-SAP-0036. Scenario: SC-SAP-0036-1."""

    def _pool(self, hours, pool=1000.0, confirm=True):
        self._periods()
        version = self._plan('store_staff', [dict(
            name='Store pool', rule_type='team_pool', amount_mode='fixed', fixed_amount=pool,
            pool_weight_basis='hours')], milestone='pos_paid', basis='order_amount')
        rule = version.rule_ids
        period = self._period(2026, 12)
        people = [self._employee('Pool %s' % i) for i in range(len(hours))]
        for person, h in zip(people, hours):
            self.env['incentive.pool.member'].create({
                'plan_id': version.plan_id.id, 'employee_id': person.id, 'pos_config_id': self.config.id})
            contribution = self.env['incentive.pool.contribution'].create({
                'period_id': period.id, 'rule_id': rule.id, 'employee_id': person.id, 'hours': h})
            if confirm:
                contribution.with_user(self.sup).action_confirm()
        return rule, period, people

    def _shares(self, rule, period, people):
        service('engine.pools').distribute_pool(self.env, rule, period)
        return [sum(self._earnings(p, earning_kind='pool').mapped('amount')) for p in people]

    def test_hours_decide_the_shares(self):
        rule, period, people = self._pool([100, 60, 40])
        self.assertEqual(self._shares(rule, period, people), [500.0, 300.0, 200.0])

    def test_rounding_difference_goes_to_the_largest_share(self):
        rule, period, people = self._pool([3, 2, 2])
        shares = self._shares(rule, period, people)
        self.assertEqual(shares, [428.58, 285.71, 285.71])
        self.assertEqual(round(sum(shares), 2), 1000.0, 'the shares sum to the pool')

    def test_unconfirmed_contributions_are_left_out(self):
        rule, period, people = self._pool([100, 60, 40])
        extra = self._employee('Pool unconfirmed')
        self.env['incentive.pool.member'].create({
            'plan_id': rule.version_id.plan_id.id, 'employee_id': extra.id, 'pos_config_id': self.config.id})
        self.env['incentive.pool.contribution'].create({
            'period_id': period.id, 'rule_id': rule.id, 'employee_id': extra.id, 'hours': 100})
        shares = self._shares(rule, period, people + [extra])
        self.assertEqual(shares, [500.0, 300.0, 200.0, 0.0])

    def test_distributing_twice_pays_once(self):
        rule, period, people = self._pool([100, 60, 40])
        self._shares(rule, period, people)
        self.assertEqual(self._shares(rule, period, people), [500.0, 300.0, 200.0])

    def test_only_a_manager_or_supervisor_confirms_hours(self):
        rule, period, people = self._pool([100], confirm=False)
        contribution = self.env['incentive.pool.contribution'].search([('employee_id', '=', people[0].id)])
        with self.assertRaises((AccessError, UserError)):
            contribution.with_user(self.cashier_user).action_confirm()
        contribution.with_user(self.mgr).action_confirm()
        self.assertEqual(contribution.confirmed_by_id, self.mgr)


@tagged('post_install', '-at_install')
class TestOverrideAcceptance(PoolCommon):
    """Requirements: FR-SAP-0037. Scenario: SC-SAP-0037-1."""

    def _setup(self, ben_amount=4000.0):
        self._periods()
        self.ben_cashier = self._employee('Ben Report', parent=self.eva)
        self._plan('cashier', [
            self._flat(10.0, name='Direct'),
            dict(name='Override', rule_type='manager_override', amount_mode='percent', rate_percent=10.0,
                 override_basis='report_earnings')], milestone='pos_paid', basis='order_amount')
        self._flat_order(self.ben_cashier, ben_amount)
        direct = self._earnings(self.ben_cashier).filtered(lambda e: e.rule_id.rule_type == 'flat')
        self._approve(direct)
        return direct

    def test_manager_earns_a_percentage_once(self):
        direct = self._setup()
        self.assertEqual(sum(direct.mapped('amount')), 400.0)
        overrides = service('engine.overrides')
        overrides.run_overrides(self.env, self.company, self._period(2026, 12))
        mine = self._earnings(self.eva, earning_kind='override')
        self.assertEqual(sum(mine.mapped('amount')), 40.0)
        overrides.run_overrides(self.env, self.company, self._period(2026, 12))
        self.assertEqual(len(self._earnings(self.eva, earning_kind='override')), len(mine),
                         'running the job twice creates no second override earning')

    def test_override_reads_approved_earnings_only(self):
        self._periods()
        self.ben_cashier = self._employee('Ben Report', parent=self.eva)
        self._plan('cashier', [
            self._flat(10.0, name='Direct'),
            dict(name='Override', rule_type='manager_override', amount_mode='percent', rate_percent=10.0,
                 override_basis='report_earnings')], milestone='pos_paid', basis='order_amount')
        self._flat_order(self.ben_cashier, 4000.0)           # earned, not approved
        service('engine.overrides').run_overrides(self.env, self.company, self._period(2026, 12))
        self.assertFalse(self._earnings(self.eva, earning_kind='override'))

    def test_manager_loop_earns_nothing_and_is_reported(self):
        direct = self._setup()
        # Eva reports to Ben and Ben to Eva: a loop
        self.eva.parent_id = self.ben_cashier
        self.ben_cashier.parent_id = self.eva
        period = self._period(2026, 12)
        service('engine.overrides').run_overrides(self.env, self.company, period)
        self.assertFalse(self._earnings(self.eva, earning_kind='override'))
        self.assertFalse(self._earnings(self.ben_cashier, earning_kind='override'))
        anomaly = self.env['incentive.period.anomaly'].search([('period_id', '=', period.id)])
        self.assertEqual(anomaly.mapped('kind'), ['unusual_override'])

    def test_chain_of_three_pays_only_direct_reports(self):
        self._periods()
        ana = self._employee('Ana Report')
        ben = self._employee('Ben Middle')
        ana.parent_id = ben
        ben.parent_id = self.eva
        self._plan('cashier', [
            self._flat(10.0, name='Direct'),
            dict(name='Override', rule_type='manager_override', amount_mode='percent', rate_percent=10.0,
                 override_basis='report_earnings')], milestone='pos_paid', basis='order_amount')
        self._flat_order(ana, 2000.0)
        self._flat_order(ben, 4000.0)
        direct = self.env['incentive.earning'].search([('rule_id.rule_type', '=', 'flat')])
        self._approve(direct)
        service('engine.overrides').run_overrides(self.env, self.company, self._period(2026, 12))
        self.assertEqual(sum(self._earnings(ben, earning_kind='override').mapped('amount')), 20.0,
                         "Ben earns on Ana's 200.00 only")
        self.assertEqual(sum(self._earnings(self.eva, earning_kind='override').mapped('amount')), 40.0,
                         "Eva earns on Ben's 400.00 only, not on Ana's")


@tagged('post_install', '-at_install')
class TestBudgetAcceptance(PoolCommon):
    """Requirements: FR-SAP-0038. Scenario: SC-SAP-0038-1."""

    def test_plan_budget_stops_the_earning_and_records_the_excess(self):
        self._periods()
        self._plan('cashier', [self._flat(10.0)], milestone='pos_paid', basis='order_amount',
                   budget_amount=5000.0)
        self._flat_order(self.anna, 49000.0, day='2026-12-02')       # 4900.00 earned
        self._flat_order(self.anna, 3000.0, day='2026-12-03')        # 300.00 calculated
        last = self._earnings(self.anna)[-1]
        self.assertEqual((last.calculated_amount, last.amount, last.capped_amount), (300.0, 100.0, 200.0))

    def test_individual_maximum_stops_the_earning(self):
        self._periods()
        self._plan('cashier', [self._flat(10.0)], milestone='pos_paid', basis='order_amount',
                   individual_max_amount=1000.0)
        self._flat_order(self.anna, 12000.0)
        earning = self._earnings(self.anna)
        self.assertEqual((earning.amount, earning.capped_amount), (1000.0, 200.0))

    def _members(self):
        self._periods()
        version = self._plan('store_staff', [self._flat(1.0)], milestone='pos_paid', basis='order_amount')
        team1 = self.env['crm.team'].create({'name': 'Incentive Team 1'})
        team2 = self.env['crm.team'].create({'name': 'Incentive Team 2'})
        return version.plan_id, team1, team2

    def _member(self, plan, team, percent=None):
        vals = {'plan_id': plan.id, 'employee_id': self.ben.id, 'team_id': team.id}
        if percent is not None:
            vals['allocation_percent'] = percent
        return vals

    def test_second_team_without_percentages_is_refused(self):
        plan, team1, team2 = self._members()
        self.env['incentive.pool.member'].create(self._member(plan, team1))
        with mute_logger('odoo.sql_db'), self.assertRaises(ValidationError):
            self.env['incentive.pool.member'].create(self._member(plan, team2))
            self.env.flush_all()

    def test_second_team_with_percentages_not_totalling_100_is_refused(self):
        plan, team1, team2 = self._members()
        with self.assertRaises(ValidationError):
            self.env['incentive.pool.member'].create([
                self._member(plan, team1, 60.0), self._member(plan, team2, 30.0)])

    def test_two_teams_totalling_100_are_accepted(self):
        plan, team1, team2 = self._members()
        members = self.env['incentive.pool.member'].create([
            self._member(plan, team1, 50.0), self._member(plan, team2, 50.0)])
        self.assertEqual(len(members), 2)

    def test_a_single_team_is_accepted(self):
        plan, team1, team2 = self._members()
        self.assertTrue(self.env['incentive.pool.member'].create(self._member(plan, team1)))

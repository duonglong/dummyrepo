"""Acceptance tests of EMPTY-2, change of 2026-12-01: award amount scope and money fields.

Requirements: FR-SAP2-0026, FR-SAP2-0009, NFR-SAP2-0002, BR-SAP2-0001
Scenarios: SC-SAP2-0026-1 (supervisor, manager and owner cases)

Every read goes through ``env(user=...)`` with no sudo. The access rules are the
only thing under test: records are built by the superuser, the way the services
will, with the participant's store and team already frozen. The main app's
groups are used as they are.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'


@tagged('post_install', '-at_install')
class TestAwardScopeAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        cls.downtown = env['pos.config'].create({'name': 'Scope Downtown'})
        cls.airport = env['pos.config'].create({'name': 'Scope Airport'})
        cls.team_dt = env['crm.team'].create({'name': 'Downtown sales'})
        cls.team_ap = env['crm.team'].create({'name': 'Airport sales'})
        Emp = env['hr.employee']
        cls.e_anna = Emp.create({'name': 'Anna'})
        cls.e_lea = Emp.create({'name': 'Lea'})

        def user(login, group, employee=None, configs=None):
            groups = [env.ref('base.group_user').id,
                      env.ref('%s.group_incentive_%s' % (MAIN, group)).id]
            vals = {
                'name': login, 'login': login, 'email': login + '@example.com',
                'company_id': cls.company.id, 'company_ids': [Command.set(cls.company.ids)],
                'group_ids': [Command.set(groups)],
            }
            if employee:
                vals['incentive_employee_id'] = employee.id
            if configs:
                vals['incentive_pos_config_ids'] = [Command.set(configs.ids)]
            return env['res.users'].with_context(no_reset_password=True).create(vals)

        cls.u_anna = user('sc_anna', 'cashier', cls.e_anna)
        cls.u_lea = user('sc_lea', 'cashier', cls.e_lea)
        cls.u_sam = user('sc_sam', 'supervisor', None, cls.downtown)
        cls.u_eva = user('sc_eva', 'sales_manager')
        cls.u_omar = user('sc_omar', 'sales_manager')
        cls.u_ada = user('sc_ada', 'admin')
        cls.u_fin = user('sc_fin', 'reviewer')
        cls.team_dt.user_id = cls.u_eva
        cls.team_ap.user_id = cls.u_omar

        cls.contest = cls._contest('Phone week', cls.u_eva)
        cls.contest_ada = cls._contest('Admin week', cls.u_ada)
        cls.contest_sam = cls._contest('Store week', cls.u_sam)
        cls.awards = {}
        for key in ('eva', 'ada', 'sam'):
            contest = {'eva': cls.contest, 'ada': cls.contest_ada, 'sam': cls.contest_sam}[key]
            cls.awards[key] = cls._awards(contest)

    @classmethod
    def _contest(cls, name, owner):
        return cls.env['incentive.contest'].create({
            'name': name, 'kind': 'ranking', 'date_start': date(2026, 12, 7),
            'date_end': date(2026, 12, 13), 'measure': 'units', 'tie_break': 'earliest',
            'visibility': 'company', 'company_id': cls.company.id, 'owner_id': owner.id,
            'pos_config_ids': [Command.set((cls.downtown + cls.airport).ids)],
            'team_ids': [Command.set((cls.team_dt + cls.team_ap).ids)],
            'state': 'running',
        })

    @classmethod
    def _awards(cls, contest):
        Part = cls.env['incentive.contest.participant']
        p_anna = Part.create({
            'contest_id': contest.id, 'employee_id': cls.e_anna.id,
            'pos_config_id': cls.downtown.id, 'team_id': cls.team_dt.id})
        p_lea = Part.create({
            'contest_id': contest.id, 'employee_id': cls.e_lea.id,
            'pos_config_id': cls.airport.id, 'team_id': cls.team_ap.id})
        contest.participant_employee_ids = [Command.set((cls.e_anna + cls.e_lea).ids)]
        Award = cls.env['incentive.contest.award']
        vals = {'contest_id': contest.id, 'award_type': 'cash', 'state': 'approved'}
        return (
            Award.create(dict(vals, participant_id=p_anna.id, amount=200.0, cost_value=200.0)),
            Award.create(dict(vals, participant_id=p_lea.id, amount=50.0, cost_value=50.0)),
        )

    def _visible(self, user, contest):
        return self.env['incentive.contest.award'].with_user(user).search(
            [('contest_id', '=', contest.id)])

    # --- SC-SAP2-0026-1: supervisor sees only own store's award amounts ---
    def test_supervisor_sees_only_own_store_amounts(self):
        """Requirements: FR-SAP2-0026. Scenario: Supervisor sees only own store's award amounts.

        Sam is assigned to Downtown only; the contest of manager Eva covers both stores.
        """
        anna_award, lea_award = self.awards['eva']
        self.assertEqual(self._visible(self.u_sam, self.contest), anna_award)
        self.assertEqual(anna_award.with_user(self.u_sam).amount, 200.0)
        with self.assertRaises(AccessError):
            lea_award.with_user(self.u_sam).read(['amount'])

    def test_supervisor_still_sees_other_store_leaderboard_row(self):
        """Requirements: FR-SAP2-0009, FR-SAP2-0026. Sam still sees Lea's leaderboard row.

        Scenario: Supervisor sees only own store's award amounts, the 'But' step.
        """
        rows = self.env['incentive.contest.participant'].with_user(self.u_sam).search(
            [('contest_id', '=', self.contest.id)]).mapped('employee_id')
        self.assertEqual(rows, self.e_anna + self.e_lea)

    # --- SC-SAP2-0026-1: manager sees only own team's award amounts ---
    def test_manager_sees_only_own_team_amounts(self):
        """Requirements: FR-SAP2-0026. Scenario: Manager sees only own team's award amounts.

        Omar leads 'Airport sales'; the contest is owned by administrator Ada.
        """
        anna_award, lea_award = self.awards['ada']
        self.assertEqual(self._visible(self.u_omar, self.contest_ada), lea_award)
        self.assertEqual(lea_award.with_user(self.u_omar).amount, 50.0)
        with self.assertRaises(AccessError):
            anna_award.with_user(self.u_omar).read(['amount'])

    def test_manager_of_the_other_team_sees_the_other_award(self):
        """Requirements: FR-SAP2-0026. Eva leads 'Downtown sales': she sees Anna's award, not Lea's."""
        anna_award, lea_award = self.awards['ada']
        self.assertEqual(self._visible(self.u_eva, self.contest_ada), anna_award)
        with self.assertRaises(AccessError):
            lea_award.with_user(self.u_eva).read(['amount'])

    # --- SC-SAP2-0026-1: owner sees every award amount ---
    def test_owner_sees_every_award_amount(self):
        """Requirements: FR-SAP2-0026. Scenario: Owner sees every award amount.

        Supervisor Sam owns 'Store week', covering Downtown and Airport.
        """
        anna_award, lea_award = self.awards['sam']
        self.assertEqual(self._visible(self.u_sam, self.contest_sam), anna_award + lea_award)
        self.assertEqual(anna_award.with_user(self.u_sam).amount, 200.0)
        self.assertEqual(lea_award.with_user(self.u_sam).amount, 50.0)

    def test_administrator_and_reviewer_see_every_award_amount(self):
        """Requirements: FR-SAP2-0026. Incentive administrators and finance/HR reviewers read all."""
        both = self.awards['eva'][0] + self.awards['eva'][1]
        for user in (self.u_ada, self.u_fin):
            self.assertEqual(self._visible(user, self.contest), both, user.login)

    def test_paid_employee_sees_only_own_award(self):
        """Requirements: FR-SAP2-0026. The employee paid reads their own award, not a colleague's."""
        anna_award, lea_award = self.awards['eva']
        self.assertEqual(self._visible(self.u_lea, self.contest), lea_award)
        self.assertEqual(lea_award.with_user(self.u_lea).amount, 50.0)
        with self.assertRaises(AccessError):
            anna_award.with_user(self.u_lea).read(['amount'])

    # --- Money fields of the contest and its prizes (review F1, design: groups on fields) ---
    def _prize_contest(self):
        contest = self.env['incentive.contest'].create({
            'name': 'Prize contest', 'kind': 'ranking', 'date_start': date(2026, 12, 7),
            'date_end': date(2026, 12, 13), 'measure': 'units', 'tie_break': 'earliest',
            'visibility': 'company', 'company_id': self.company.id, 'owner_id': self.u_eva.id,
            'pos_config_ids': [Command.set(self.downtown.ids)], 'budget_amount': 1000.0,
        })
        prize = self.env['incentive.contest.prize'].create({
            'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
            'award_type': 'cash', 'amount': 100.0})
        contest.participant_employee_ids = [Command.set(self.e_anna.ids)]
        return contest, prize

    def test_staff_cannot_read_budget_and_prize_amounts(self):
        """Requirements: FR-SAP2-0026, NFR-SAP2-0002, BR-SAP2-0001. Staff never see contest money.

        Anna takes part: she reads the contest and the prize type, but the budget,
        the approved cost, the remaining budget and the prize amount are refused.
        """
        contest, prize = self._prize_contest()
        as_anna = contest.with_user(self.u_anna)
        self.assertEqual(as_anna.name, 'Prize contest')
        for fname in ('budget_amount', 'approved_cost', 'remaining_budget', 'max_rank_prize_cost'):
            with self.assertRaises(AccessError, msg=fname):
                as_anna.read([fname])
        prize_anna = prize.with_user(self.u_anna)
        self.assertEqual(prize_anna.award_type, 'cash')
        for fname in ('amount', 'cost_value'):
            with self.assertRaises(AccessError, msg=fname):
                prize_anna.read([fname])

    def test_managers_and_reviewers_read_budget_and_prize_amounts(self):
        """Requirements: FR-SAP2-0026. Owner, supervisor, administrator, reviewer read the money."""
        contest, prize = self._prize_contest()
        for user in (self.u_eva, self.u_sam, self.u_ada, self.u_fin):
            self.assertEqual(contest.with_user(user).budget_amount, 1000.0, user.login)
            self.assertEqual(prize.with_user(user).amount, 100.0, user.login)

    # --- Supervisor write lines, exercised positively (review Q2) ---
    def test_supervisor_writes_own_contest_only(self):
        """Requirements: NFR-SAP2-0002. A supervisor who owns a contest writes it and its prize.

        The same supervisor cannot write a contest owned by someone else.
        """
        contest = self.contest_sam.with_user(self.u_sam)
        contest.write({'name': 'Store week renamed'})
        self.assertEqual(self.contest_sam.name, 'Store week renamed')
        prize = self.env['incentive.contest.prize'].with_user(self.u_sam).create({
            'contest_id': self.contest_sam.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
            'award_type': 'badge', 'badge_name': 'Star'})
        prize.write({'badge_name': 'Super star'})
        self.assertEqual(prize.badge_name, 'Super star')
        with self.assertRaises(AccessError):
            self.contest.with_user(self.u_sam).write({'name': 'Hijacked'})

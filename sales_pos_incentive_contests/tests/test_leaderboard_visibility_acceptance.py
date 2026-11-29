"""Acceptance tests of EMPTY-23 (leaderboard visibility).

Requirements: FR-SAP2-0009, BR-SAP2-0001
Scenarios: SC-SAP2-0009-1 (Store-wide leaderboard; Personal)

Every read goes through ``with_user`` with no sudo. The viewer lists of the
rows are set directly: their computation at refresh is the build's, and the
form step of opening a leaderboard is a record read, tested as a search.
The cashier group is the main app's group_incentive_cashier.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'


@tagged('post_install', '-at_install')
class TestLeaderboardVisibilityAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        Emp = env['hr.employee']
        cls.e_anna = Emp.create({'name': 'Anna'})
        cls.e_ben = Emp.create({'name': 'Ben'})
        cls.e_lea = Emp.create({'name': 'Lea'})

        def cashier(login, employee):
            return env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'email': login + '@example.com',
                'company_id': env.company.id,
                'company_ids': [Command.set(env.company.ids)],
                'group_ids': [Command.set([
                    env.ref('base.group_user').id,
                    env.ref('%s.group_incentive_cashier' % MAIN).id])],
                'incentive_employee_id': employee.id,
            })

        cls.u_anna = cashier('vis_anna', cls.e_anna)
        cls.u_lea = cashier('vis_lea', cls.e_lea)

        base = {
            'kind': 'ranking', 'date_start': date(2026, 12, 7),
            'date_end': date(2026, 12, 13), 'measure': 'units',
            'tie_break': 'earliest', 'company_id': env.company.id,
            'owner_id': env.user.id, 'state': 'running',
        }
        Contest = env['incentive.contest']
        cls.store_contest = Contest.create(dict(
            base, name='Premium phones', visibility='store',
            pos_config_ids=[Command.set(cls.downtown.ids)]))
        cls.personal_contest = Contest.create(dict(
            base, name='Personal', visibility='personal'))

        Part = env['incentive.contest.participant']
        vals = lambda c, e, units, rank: {
            'contest_id': c.id, 'employee_id': e.id,
            'measure_value': units, 'rank': rank}
        cls.s_anna = Part.create(vals(cls.store_contest, cls.e_anna, 7, 1))
        cls.s_ben = Part.create(vals(cls.store_contest, cls.e_ben, 4, 2))
        cls.s_lea = Part.create(vals(cls.store_contest, cls.e_lea, 9, 1))
        downtown = cls.e_anna + cls.e_ben
        for p in (cls.s_anna, cls.s_ben):
            p.viewer_employee_ids = [Command.set(downtown.ids)]
        cls.s_lea.viewer_employee_ids = [Command.set(cls.e_lea.ids)]
        cls.store_contest.participant_employee_ids = [
            Command.set((downtown + cls.e_lea).ids)]

        cls.p_anna = Part.create(vals(cls.personal_contest, cls.e_anna, 3, 1))
        cls.p_ben = Part.create(vals(cls.personal_contest, cls.e_ben, 5, 2))
        cls.p_anna.viewer_employee_ids = [Command.set(cls.e_anna.ids)]
        cls.p_ben.viewer_employee_ids = [Command.set(cls.e_ben.ids)]
        cls.personal_contest.participant_employee_ids = [
            Command.set((cls.e_anna + cls.e_ben).ids)]

    def _rows(self, user, contest):
        return self.env['incentive.contest.participant'].with_user(user).search(
            [('contest_id', '=', contest.id)])

    def test_store_wide_anna_sees_downtown_rows_with_rank_and_units(self):
        """Requirements: FR-SAP2-0009. Store-wide: Anna sees all Downtown rows with rank and units."""
        rows = self._rows(self.u_anna, self.store_contest)
        self.assertEqual(rows.mapped('employee_id'), self.e_anna + self.e_ben)
        by_emp = {r.employee_id: (r.rank, r.measure_value) for r in rows}
        self.assertEqual(by_emp[self.e_anna], (1, 7))
        self.assertEqual(by_emp[self.e_ben], (2, 4))

    def test_store_wide_rows_carry_no_amounts(self):
        """Requirements: FR-SAP2-0009, BR-SAP2-0001. The rows Anna reads hold no monetary field."""
        fields_ = self.env['incentive.contest.participant']._fields
        self.assertFalse([n for n, f in fields_.items() if f.type == 'monetary'])
        rows = self._rows(self.u_anna, self.store_contest)
        self.assertTrue(rows)

    def test_store_wide_airport_cashier_cannot_read_rows(self):
        """Requirements: FR-SAP2-0009. Lea of Airport cannot read the Downtown rows."""
        rows = self._rows(self.u_lea, self.store_contest)
        self.assertFalse(rows & (self.s_anna + self.s_ben))
        with self.assertRaises(AccessError):
            self.s_anna.with_user(self.u_lea).read(['rank'])

    def test_personal_contest_shows_only_own_row(self):
        """Requirements: FR-SAP2-0009. Personal: Anna sees only her own row."""
        rows = self._rows(self.u_anna, self.personal_contest)
        self.assertEqual(rows.mapped('employee_id'), self.e_anna)
        with self.assertRaises(AccessError):
            self.p_ben.with_user(self.u_anna).read(['rank'])

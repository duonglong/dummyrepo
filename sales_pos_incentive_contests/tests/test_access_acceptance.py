"""Acceptance tests of EMPTY-2 (access rights and record rules per role).

Requirements: FR-SAP2-0009, FR-SAP2-0026, FR-SAP2-0025, NFR-SAP2-0002
Scenarios: SC-SAP2-0009-1, SC-SAP2-0025-1, SC-SAP2-0026-1

Every read goes through ``env(user=...)`` with no sudo. Viewer lists of the
leaderboard rows are set directly: their computation is a later task.
The group names are the main app's.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'


@tagged('post_install', '-at_install')
class TestContestAccessAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company_a = env.company
        cls.company_b = env['res.company'].create({'name': 'Access Co B'})
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        cls.airport = env['pos.config'].create({'name': 'Airport'})
        cls.team = env['crm.team'].create({'name': 'Downtown team'})
        Emp = env['hr.employee']
        cls.e_anna = Emp.create({'name': 'Anna'})
        cls.e_tom = Emp.create({'name': 'Tom'})
        cls.e_lea = Emp.create({'name': 'Lea'})
        cls.e_dana = Emp.create({'name': 'Dana'})
        cls.e_eva = Emp.create({'name': 'Eva'})
        cls.e_pat = Emp.create({'name': 'Pat (portal)'})

        def user(login, group, employee=None, configs=None, extra=None):
            groups = [env.ref('base.group_user').id] if group != 'portal' else []
            groups.append(env.ref('base.group_portal').id if group == 'portal'
                          else env.ref('%s.group_incentive_%s' % (MAIN, group)).id)
            vals = {
                'name': login, 'login': login, 'email': login + '@example.com',
                'company_id': cls.company_a.id, 'company_ids': [Command.set(cls.company_a.ids)],
                'group_ids': [Command.set(groups)],
            }
            if employee:
                vals['incentive_employee_id'] = employee.id
            if configs:
                vals['incentive_pos_config_ids'] = [Command.set(configs.ids)]
            vals.update(extra or {})
            return env['res.users'].with_context(no_reset_password=True).create(vals)

        cls.u_anna = user('acc_anna', 'cashier', cls.e_anna)
        cls.u_lea = user('acc_lea', 'cashier', cls.e_lea)
        cls.u_dana = user('acc_dana', 'cashier', cls.e_dana)
        cls.u_rep = user('acc_rep', 'sales_rep', cls.e_tom)
        cls.u_sup = user('acc_sup', 'supervisor', None, cls.downtown)
        cls.u_eva = user('acc_eva', 'sales_manager', cls.e_eva)
        cls.u_adm = user('acc_adm', 'admin')
        cls.u_fin = user('acc_fin', 'reviewer')
        cls.u_det = user('acc_det', 'detail_viewer')
        cls.u_prt = user('acc_prt', 'portal', cls.e_pat)
        cls.team.user_id = cls.u_eva
        # a manager who belongs to company B only: owner of the company B contest
        # (check_company refuses an owner of another company)
        cls.u_bob = user('acc_bob', 'sales_manager', None, None, {
            'company_id': cls.company_b.id,
            'company_ids': [Command.set(cls.company_b.ids)]})

        Contest = env['incentive.contest']
        base = {
            'kind': 'ranking', 'date_start': date(2026, 12, 7), 'date_end': date(2026, 12, 13),
            'measure': 'units', 'tie_break': 'earliest', 'company_id': cls.company_a.id,
            'owner_id': cls.u_eva.id, 'pos_config_ids': [Command.set(cls.downtown.ids)],
            'state': 'running',
        }
        cls.contest = Contest.create(dict(base, name='Store contest', visibility='store'))
        cls.personal = Contest.create(dict(base, name='Personal contest', visibility='personal'))
        cls.contest_b = Contest.create(dict(
            base, name='B contest', visibility='company', company_id=cls.company_b.id,
            owner_id=cls.u_bob.id, pos_config_ids=[Command.clear()]))

        Part = env['incentive.contest.participant']
        cls.p_anna, cls.p_tom, cls.p_lea, cls.p_dana, cls.p_pat = [
            Part.create({'contest_id': cls.contest.id, 'employee_id': e.id})
            for e in (cls.e_anna, cls.e_tom, cls.e_lea, cls.e_dana, cls.e_pat)]
        downtown_emps = cls.e_anna + cls.e_tom + cls.e_dana
        for p in (cls.p_anna, cls.p_tom, cls.p_dana):
            p.viewer_employee_ids = [Command.set(downtown_emps.ids)]
        cls.p_lea.viewer_employee_ids = [Command.set(cls.e_lea.ids)]
        cls.p_pat.viewer_employee_ids = [Command.set(cls.e_pat.ids)]
        cls.contest.participant_employee_ids = [
            Command.set((downtown_emps + cls.e_lea + cls.e_pat).ids)]
        cls.pp_anna = Part.create({'contest_id': cls.personal.id, 'employee_id': cls.e_anna.id})
        cls.pp_tom = Part.create({'contest_id': cls.personal.id, 'employee_id': cls.e_tom.id})
        cls.pp_anna.viewer_employee_ids = [Command.set(cls.e_anna.ids)]
        cls.pp_tom.viewer_employee_ids = [Command.set(cls.e_tom.ids)]
        cls.personal.participant_employee_ids = [Command.set((cls.e_anna + cls.e_tom).ids)]

        cls.award = env['incentive.contest.award'].create({
            'contest_id': cls.contest.id, 'participant_id': cls.p_dana.id,
            'award_type': 'cash', 'amount': 200.0, 'cost_value': 200.0, 'state': 'approved'})

    def _as(self, user, model):
        return self.env[model].with_user(user)

    def _rows(self, user, contest):
        return self._as(user, 'incentive.contest.participant').search(
            [('contest_id', '=', contest.id)]).mapped('employee_id')

    # --- SC-SAP2-0009-1 ---
    def test_store_wide_leaderboard(self):
        """Requirements: FR-SAP2-0009. Scenario: Store-wide leaderboard."""
        self.assertEqual(self._rows(self.u_anna, self.contest),
                         self.e_anna + self.e_tom + self.e_dana)
        self.assertFalse(self._rows(self.u_lea, self.contest) & (self.e_anna + self.e_tom + self.e_dana))

    def test_lea_cannot_read_downtown_row(self):
        """Requirements: FR-SAP2-0009. Lea of Airport cannot read a Downtown row."""
        with self.assertRaises(AccessError):
            self.p_anna.with_user(self.u_lea).read(['rank'])

    def test_personal_leaderboard(self):
        """Requirements: FR-SAP2-0009. Scenario: Personal, only the own row."""
        self.assertEqual(self._rows(self.u_anna, self.personal), self.e_anna)

    def test_supervisors_managers_see_every_row(self):
        """Requirements: FR-SAP2-0009. Owner, supervisor in scope, admin, reviewer see every row."""
        for user in (self.u_eva, self.u_sup, self.u_adm, self.u_fin):
            self.assertEqual(len(self._rows(user, self.contest)), 5, user.login)
            self.assertEqual(len(self._rows(user, self.personal)), 2, user.login)

    def test_rows_have_no_money(self):
        """Requirements: FR-SAP2-0009 and BR-SAP2-0001. No monetary field on a row."""
        fields_ = self.env['incentive.contest.participant']._fields
        self.assertFalse([n for n, f in fields_.items() if f.type == 'monetary'])

    def test_portal_reads_only_own_row(self):
        """Requirements: NFR-SAP2-0002. Portal staff read only their own participant row."""
        rows = self._rows(self.u_prt, self.contest)
        self.assertEqual(rows, self.e_pat)
        with self.assertRaises(AccessError):
            self.p_anna.with_user(self.u_prt).read(['rank'])

    def test_participant_entry_read_only(self):
        """Requirements: NFR-SAP2-0002. FIN, CSH cannot write participants, entries or awards."""
        for user in (self.u_fin, self.u_anna):
            for model in ('incentive.contest.participant', 'incentive.contest.entry',
                          'incentive.contest.award'):
                for op in ('create', 'write', 'unlink'):
                    with self.assertRaises(AccessError, msg='%s %s %s' % (user.login, model, op)):
                        self.env[model].with_user(user).check_access(op)

    # --- SC-SAP2-0025-1 ---
    def test_other_company_hidden(self):
        """Requirements: FR-SAP2-0025. Scenario: Other company hidden."""
        for user in (self.u_eva, self.u_adm, self.u_fin, self.u_det):
            found = self._as(user, 'incentive.contest').search([])
            self.assertIn(self.contest, found, user.login)
            self.assertNotIn(self.contest_b, found, user.login)
            with self.assertRaises(AccessError, msg=user.login):
                self.contest_b.with_user(user).read(['name'])

    def test_contest_visibility_per_role(self):
        """Requirements: NFR-SAP2-0002. Which role reads which contest."""
        self.assertIn(self.contest, self._as(self.u_anna, 'incentive.contest').search([]))
        self.assertIn(self.contest, self._as(self.u_prt, 'incentive.contest').search([]))
        self.assertIn(self.contest, self._as(self.u_sup, 'incentive.contest').search([]))
        # a cashier who is no participant of a contest does not see it
        self.assertNotIn(self.personal, self._as(self.u_dana, 'incentive.contest').search([]))
        self.assertIn(self.contest, self._as(self.u_det, 'incentive.contest').search([]))

    def test_contest_write_rights(self):
        """Requirements: NFR-SAP2-0002. ADM, SUP, MGR write contests; FIN, CSH do not."""
        for user in (self.u_adm, self.u_eva):
            self.env['incentive.contest'].with_user(user).check_access('write')
        for user in (self.u_fin, self.u_anna, self.u_det):
            with self.assertRaises(AccessError, msg=user.login):
                self.env['incentive.contest'].with_user(user).check_access('write')

    # --- SC-SAP2-0026-1 ---
    def test_other_participant_cannot_read_amount(self):
        """Requirements: FR-SAP2-0026. Scenario: Anna cannot read Dana's award; Dana sees 200.00."""
        Award = self.env['incentive.contest.award']
        self.assertFalse(Award.with_user(self.u_anna).search([('id', '=', self.award.id)]))
        with self.assertRaises(AccessError):
            self.award.with_user(self.u_anna).read(['amount'])
        self.assertEqual(self.award.with_user(self.u_dana).amount, 200.0)

    def test_award_readers(self):
        """Requirements: FR-SAP2-0026. Owner, admin, reviewer read the amount; detail viewer does not."""
        for user in (self.u_eva, self.u_adm, self.u_fin):
            self.assertEqual(self.award.with_user(user).amount, 200.0, user.login)
        with self.assertRaises(AccessError):
            self.award.with_user(self.u_det).read(['amount'])
        with self.assertRaises(AccessError):
            self.award.with_user(self.u_lea).read(['amount'])

    def test_every_model_has_access_line(self):
        """Requirements: NFR-SAP2-0002. Every stored model of the module has an access line."""
        models = self.env['ir.model'].sudo().search(
            [('model', '=like', 'incentive.contest%'), ('transient', '=', False)])
        self.assertTrue(models)
        for model in models:
            lines = self.env['ir.access'].sudo().search([('model_id', '=', model.id)])
            self.assertTrue(lines, 'no access line for %s' % model.model)

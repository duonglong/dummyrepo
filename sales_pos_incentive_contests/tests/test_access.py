"""Access rights and record rules of the contest models, one check per role and model.

Requirements: FR-SAP2-0009, FR-SAP2-0025, FR-SAP2-0026, NFR-SAP2-0002
Scenarios: SC-SAP2-0009-1, SC-SAP2-0025-1, SC-SAP2-0026-1

Every read goes through ``with_user`` and no test uses sudo to read.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
PARTICIPANT = 'incentive.contest.participant'
AWARD = 'incentive.contest.award'
ENTRY = 'incentive.contest.entry'
CONTEST = 'incentive.contest'


@tagged('post_install', '-at_install')
class TestContestAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company_a = env.company
        cls.company_b = env['res.company'].create({'name': 'Access test company B'})
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        cls.airport = env['pos.config'].create({'name': 'Airport'})
        cls.team = env['crm.team'].create({'name': 'Downtown team'})
        cls.other_team = env['crm.team'].create({'name': 'Airport team'})
        emp = env['hr.employee']
        cls.e_anna, cls.e_tom, cls.e_lea, cls.e_dana, cls.e_eva, cls.e_pat = [
            emp.create({'name': name}) for name in ('Anna', 'Tom', 'Lea', 'Dana', 'Eva', 'Pat')]

        def user(login, group, employee=None, configs=None):
            groups = [env.ref('base.group_user').id]
            if group == 'portal':
                groups = [env.ref('base.group_portal').id]
            else:
                groups.append(env.ref('%s.group_incentive_%s' % (MAIN, group)).id)
            vals = {
                'name': login, 'login': login, 'email': login + '@example.com',
                'company_id': cls.company_a.id, 'company_ids': [Command.set(cls.company_a.ids)],
                'group_ids': [Command.set(groups)],
            }
            if employee:
                vals['incentive_employee_id'] = employee.id
            if configs:
                vals['incentive_pos_config_ids'] = [Command.set(configs.ids)]
            return env['res.users'].with_context(no_reset_password=True).create(vals)

        cls.u_anna = user('acx_anna', 'cashier', cls.e_anna)
        cls.u_lea = user('acx_lea', 'cashier', cls.e_lea)
        cls.u_dana = user('acx_dana', 'cashier', cls.e_dana)
        cls.u_rep = user('acx_rep', 'sales_rep', cls.e_tom)
        cls.u_sup = user('acx_sup', 'supervisor', None, cls.downtown)
        cls.u_sup_air = user('acx_sup_air', 'supervisor', None, cls.airport)
        cls.u_eva = user('acx_eva', 'sales_manager', cls.e_eva)
        cls.u_mgr_other = user('acx_mgr_other', 'sales_manager')
        cls.u_adm = user('acx_adm', 'admin')
        cls.u_fin = user('acx_fin', 'reviewer')
        cls.u_det = user('acx_det', 'detail_viewer')
        cls.u_prt = user('acx_prt', 'portal', cls.e_pat)
        cls.e_b = emp.create({'name': 'Bea', 'company_id': cls.company_b.id})
        cls.team.user_id = cls.u_eva
        cls.other_team.user_id = cls.u_mgr_other

        base = {
            'kind': 'ranking', 'date_start': date(2026, 12, 7), 'date_end': date(2026, 12, 13),
            'measure': 'units', 'tie_break': 'earliest', 'company_id': cls.company_a.id,
            'owner_id': cls.u_eva.id, 'pos_config_ids': [Command.set(cls.downtown.ids)],
            'team_ids': [Command.set(cls.team.ids)], 'state': 'running',
        }
        contest = env[CONTEST]
        cls.contest = contest.create(dict(base, name='Store contest', visibility='store'))
        cls.personal = contest.create(dict(base, name='Personal contest', visibility='personal'))
        cls.team_only = contest.create(dict(base, name='Team contest', visibility='team'))
        cls.company_wide = contest.create(dict(base, name='Company contest', visibility='company'))
        cls.contest_b = contest.create(dict(
            base, name='B contest', visibility='company', company_id=cls.company_b.id,
            owner_id=env['res.users'].with_context(no_reset_password=True).create({
                'name': 'B owner', 'login': 'acx_owner_b', 'company_id': cls.company_b.id,
                'company_ids': [Command.set(cls.company_b.ids)]}).id,
            pos_config_ids=[Command.clear()], team_ids=[Command.clear()]))

        part = env[PARTICIPANT]
        downtown_emps = cls.e_anna + cls.e_tom + cls.e_dana
        cls.p_anna, cls.p_tom, cls.p_lea, cls.p_dana, cls.p_pat = [
            part.create({'contest_id': cls.contest.id, 'employee_id': e.id, 'pos_config_id': config.id})
            for e, config in ((cls.e_anna, cls.downtown), (cls.e_tom, cls.downtown), (cls.e_lea, cls.airport),
                              (cls.e_dana, cls.downtown), (cls.e_pat, cls.airport))]
        for row in (cls.p_anna, cls.p_tom, cls.p_dana):
            row.viewer_employee_ids = [Command.set(downtown_emps.ids)]
        cls.p_lea.viewer_employee_ids = [Command.set(cls.e_lea.ids)]
        cls.p_pat.viewer_employee_ids = [Command.set(cls.e_pat.ids)]
        cls.contest.participant_employee_ids = [Command.set(
            (downtown_emps + cls.e_lea + cls.e_pat).ids)]

        cls.pp_anna = part.create({'contest_id': cls.personal.id, 'employee_id': cls.e_anna.id})
        cls.pp_tom = part.create({'contest_id': cls.personal.id, 'employee_id': cls.e_tom.id})
        cls.pp_anna.viewer_employee_ids = [Command.set(cls.e_anna.ids)]
        cls.pp_tom.viewer_employee_ids = [Command.set(cls.e_tom.ids)]
        cls.personal.participant_employee_ids = [Command.set((cls.e_anna + cls.e_tom).ids)]

        cls.pt_anna = part.create({'contest_id': cls.team_only.id, 'employee_id': cls.e_anna.id})
        cls.pt_tom = part.create({'contest_id': cls.team_only.id, 'employee_id': cls.e_tom.id})
        cls.pt_lea = part.create({'contest_id': cls.team_only.id, 'employee_id': cls.e_lea.id})
        for row in (cls.pt_anna, cls.pt_tom):
            row.viewer_employee_ids = [Command.set((cls.e_anna + cls.e_tom).ids)]
        cls.pt_lea.viewer_employee_ids = [Command.set(cls.e_lea.ids)]
        cls.team_only.participant_employee_ids = [Command.set(
            (cls.e_anna + cls.e_tom + cls.e_lea).ids)]

        cls.pc_anna = part.create({'contest_id': cls.company_wide.id, 'employee_id': cls.e_anna.id})
        cls.pc_lea = part.create({'contest_id': cls.company_wide.id, 'employee_id': cls.e_lea.id})
        cls.company_wide.participant_employee_ids = [Command.set((cls.e_anna + cls.e_lea).ids)]

        cls.award = env[AWARD].create({
            'contest_id': cls.contest.id, 'participant_id': cls.p_dana.id,
            'award_type': 'cash', 'amount': 200.0, 'cost_value': 200.0, 'state': 'approved'})
        cls.award_airport = env[AWARD].create({
            'contest_id': cls.contest.id, 'participant_id': cls.p_lea.id,
            'award_type': 'cash', 'amount': 50.0, 'cost_value': 50.0, 'state': 'approved'})
        cls.milestone = env['incentive.contest.milestone'].create({
            'contest_id': cls.contest.id, 'threshold': 10.0, 'label': 'Ten'})
        cls.prize = env['incentive.contest.prize'].create({
            'contest_id': cls.contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
            'award_type': 'cash', 'amount': 100.0, 'cost_value': 100.0})
        cls.entry = env[ENTRY].create({
            'contest_id': cls.contest.id, 'participant_id': cls.p_anna.id,
            'credit_id': env['incentive.credit'].create({}).id, 'excluded_reason': 'returned'})

    def _as(self, user, model):
        return self.env[model].with_user(user)

    def _rows(self, user, contest):
        return self._as(user, PARTICIPANT).search([('contest_id', '=', contest.id)]).employee_id

    def _can_read(self, user, record):
        try:
            return bool(record.with_user(user).search([('id', '=', record.id)]))
        except AccessError:
            return False

    # --- contest, one test per role ---
    def test_contest_cashier_and_rep_read_only_their_contests(self):
        """Requirements: NFR-SAP2-0002. CSH and REP read the contests they take part in."""
        found = self._as(self.u_anna, CONTEST).search([])
        self.assertEqual(found, self.contest + self.personal + self.team_only + self.company_wide)
        self.assertEqual(self._as(self.u_dana, CONTEST).search([]), self.contest)
        self.assertEqual(self._as(self.u_rep, CONTEST).search([]),
                         self.contest + self.personal + self.team_only)

    def test_contest_supervisor_reads_stores_in_scope(self):
        """Requirements: NFR-SAP2-0002. SUP reads the contests of their stores only."""
        self.assertEqual(self._as(self.u_sup, CONTEST).search([]),
                         self.contest + self.personal + self.team_only + self.company_wide)
        self.assertFalse(self._as(self.u_sup_air, CONTEST).search([]) & self.contest)

    def test_contest_manager_reads_own_and_team_contests(self):
        """Requirements: NFR-SAP2-0002. MGR reads contests they own or whose team they lead."""
        self.assertIn(self.contest, self._as(self.u_eva, CONTEST).search([]))
        self.assertFalse(self._as(self.u_mgr_other, CONTEST).search([]))

    def test_contest_company_roles(self):
        """Requirements: FR-SAP2-0025. ADM, FIN, DET read every contest of their company, never company B."""
        for user in (self.u_adm, self.u_fin, self.u_det):
            found = self._as(user, CONTEST).search([])
            self.assertEqual(found, self.contest + self.personal + self.team_only + self.company_wide, user.login)
            with self.assertRaises(AccessError, msg=user.login):
                self.contest_b.with_user(user).read(['name'])

    def test_contest_portal_reads_own_contests(self):
        """Requirements: NFR-SAP2-0002. PRT reads the contests they take part in."""
        self.assertEqual(self._as(self.u_prt, CONTEST).search([]), self.contest)

    def test_contest_write_rights_by_role(self):
        """Requirements: NFR-SAP2-0002. ADM writes in the company; SUP and MGR only their own contests; FIN, CSH, DET none."""
        self.contest.with_user(self.u_adm).write({'name': 'Renamed by admin'})
        self.contest.with_user(self.u_eva).write({'name': 'Renamed by owner'})
        for user in (self.u_sup, self.u_fin, self.u_anna, self.u_det, self.u_prt):
            with self.assertRaises(AccessError, msg=user.login):
                self.contest.with_user(user).write({'name': 'Nope'})
        with self.assertRaises(AccessError):
            self.contest_b.with_user(self.u_adm).write({'name': 'Other company'})

    def test_contest_unlink_by_owner_and_admin(self):
        """Requirements: NFR-SAP2-0002. The owner and ADM may delete; FIN and CSH may not."""
        for user in (self.u_eva, self.u_adm):
            self.contest.with_user(user).check_access('unlink')
        for user in (self.u_fin, self.u_anna, self.u_det):
            with self.assertRaises(AccessError, msg=user.login):
                self._as(user, CONTEST).check_access('unlink')
        with self.assertRaises(AccessError):
            self.contest.with_user(self.u_sup).check_access('unlink')

    # --- participant (leaderboard rows) ---
    def test_store_wide_rows(self):
        """Requirements: FR-SAP2-0009. Anna sees the Downtown rows; Lea of Airport none of them."""
        downtown = self.e_anna + self.e_tom + self.e_dana
        self.assertEqual(self._rows(self.u_anna, self.contest), downtown)
        self.assertFalse(self._rows(self.u_lea, self.contest) & downtown)
        with self.assertRaises(AccessError):
            self.p_anna.with_user(self.u_lea).read(['rank'])

    def test_personal_rows(self):
        """Requirements: FR-SAP2-0009. A personal contest shows Anna her own row only."""
        self.assertEqual(self._rows(self.u_anna, self.personal), self.e_anna)

    def test_team_only_rows(self):
        """Requirements: FR-SAP2-0009. A team-only contest shows only the participants of the same team."""
        self.assertEqual(self._rows(self.u_anna, self.team_only), self.e_anna + self.e_tom)
        self.assertEqual(self._rows(self.u_lea, self.team_only), self.e_lea)

    def test_company_wide_rows(self):
        """Requirements: FR-SAP2-0009. A company-wide contest shows every participant to every participant."""
        self.assertEqual(self._rows(self.u_anna, self.company_wide), self.e_anna + self.e_lea)
        self.assertEqual(self._rows(self.u_lea, self.company_wide), self.e_anna + self.e_lea)
        self.assertFalse(self._rows(self.u_dana, self.company_wide))

    def test_rep_reads_own_row(self):
        """Requirements: FR-SAP2-0009. A sales rep sees the rows their viewer list names."""
        self.assertEqual(self._rows(self.u_rep, self.contest), self.e_anna + self.e_tom + self.e_dana)

    def test_scope_roles_read_every_row(self):
        """Requirements: FR-SAP2-0009. The owner, supervisor in scope, ADM, FIN and DET read every row."""
        for user in (self.u_eva, self.u_sup, self.u_adm, self.u_fin, self.u_det):
            self.assertEqual(len(self._rows(user, self.contest)), 5, user.login)
            self.assertEqual(len(self._rows(user, self.personal)), 2, user.login)

    def test_supervisor_of_other_store_reads_only_their_store(self):
        """Requirements: FR-SAP2-0009. Airport's supervisor reads the Airport rows of a contest of Downtown only through its stores."""
        rows = self._rows(self.u_sup_air, self.contest)
        self.assertEqual(rows, self.e_lea + self.e_pat)

    def test_manager_of_other_team_reads_no_row(self):
        """Requirements: FR-SAP2-0009. A manager of another team reads no row of this contest."""
        self.assertFalse(self._rows(self.u_mgr_other, self.contest))

    def test_portal_reads_only_own_row(self):
        """Requirements: NFR-SAP2-0002. Portal staff read only their own row; a foreign id is refused."""
        self.assertEqual(self._rows(self.u_prt, self.contest), self.e_pat)
        with self.assertRaises(AccessError):
            self.p_anna.with_user(self.u_prt).read(['rank'])

    def test_other_company_rows_hidden(self):
        """Requirements: FR-SAP2-0025. A row of company B is never returned to a user of company A."""
        row = self.env[PARTICIPANT].create({
            'contest_id': self.contest_b.id, 'employee_id': self.e_b.id})
        for user in (self.u_adm, self.u_fin, self.u_det):
            self.assertFalse(self._as(user, PARTICIPANT).search([('id', '=', row.id)]), user.login)

    def test_participants_and_entries_are_read_only_for_everyone(self):
        """Requirements: NFR-SAP2-0002. No group creates, writes or deletes participants, entries or awards."""
        users = (self.u_fin, self.u_anna, self.u_rep, self.u_sup, self.u_eva, self.u_adm, self.u_det, self.u_prt)
        for user in users:
            for model in (PARTICIPANT, ENTRY, AWARD):
                for operation in ('create', 'write', 'unlink'):
                    with self.assertRaises(AccessError, msg='%s %s %s' % (user.login, model, operation)):
                        self._as(user, model).check_access(operation)

    # --- award amount privacy ---
    def test_award_amount_private_to_the_winner(self):
        """Requirements: FR-SAP2-0026. Anna cannot read Dana's award; Dana reads 200.00."""
        self.assertFalse(self._can_read(self.u_anna, self.award))
        with self.assertRaises(AccessError):
            self.award.with_user(self.u_anna).read(['amount'])
        self.assertEqual(self.award.with_user(self.u_dana).amount, 200.0)

    def test_award_readers(self):
        """Requirements: FR-SAP2-0026. The owner, ADM, FIN and the supervisor in scope read it; DET, REP and others do not."""
        for user in (self.u_eva, self.u_adm, self.u_fin, self.u_sup):
            self.assertEqual(self.award.with_user(user).amount, 200.0, user.login)
        for user in (self.u_det, self.u_lea, self.u_rep, self.u_prt, self.u_mgr_other):
            with self.assertRaises(AccessError, msg=user.login):
                self.award.with_user(user).read(['amount'])

    def test_award_supervisor_scope_and_company(self):
        """Requirements: FR-SAP2-0026, FR-SAP2-0025. Airport's supervisor reads the Airport award; no other company reads any."""
        self.assertEqual(self._as(self.u_sup_air, AWARD).search([]), self.award_airport)
        award_b = self.env[AWARD].create({
            'contest_id': self.contest_b.id,
            'participant_id': self.env[PARTICIPANT].create({
                'contest_id': self.contest_b.id, 'employee_id': self.e_b.id}).id,
            'award_type': 'cash', 'amount': 1.0, 'cost_value': 1.0})
        self.assertFalse(self._as(self.u_adm, AWARD).search([('id', '=', award_b.id)]))

    def test_award_portal_reads_own(self):
        """Requirements: FR-SAP2-0026. Portal staff read their own award."""
        own = self.env[AWARD].create({
            'contest_id': self.contest.id, 'participant_id': self.p_pat.id,
            'award_type': 'cash', 'amount': 5.0, 'cost_value': 5.0})
        self.assertEqual(self._as(self.u_prt, AWARD).search([]), own)

    # --- entries, milestones, prizes ---
    def test_entry_readers(self):
        """Requirements: NFR-SAP2-0002. Supervisor in scope, owner, ADM and FIN read excluded sales; CSH, DET do not."""
        for user in (self.u_eva, self.u_sup, self.u_adm, self.u_fin):
            self.assertTrue(self._can_read(user, self.entry), user.login)
        for user in (self.u_anna, self.u_det, self.u_prt, self.u_sup_air):
            self.assertFalse(self._can_read(user, self.entry), user.login)

    def test_milestones_and_prizes_follow_the_contest(self):
        """Requirements: NFR-SAP2-0002. Whoever reads the contest reads its milestones and prizes; nobody else."""
        for record in (self.milestone, self.prize):
            for user in (self.u_anna, self.u_prt, self.u_sup, self.u_eva, self.u_adm, self.u_fin, self.u_det):
                self.assertTrue(self._can_read(user, record), user.login)
            self.assertFalse(self._can_read(self.u_mgr_other, record))
            record.with_user(self.u_adm).write({'sequence': 5} if record is self.milestone else {'points': 1})
            for user in (self.u_fin, self.u_anna):
                with self.assertRaises(AccessError, msg=user.login):
                    record.with_user(user).write({})

    def test_every_model_has_access_lines(self):
        """Requirements: NFR-SAP2-0002. Every stored model the module defines has an access line.

        The stand-ins of main-app records stay out until the follow-up removes them.
        """
        stand_ins = {'incentive.region', 'incentive.credit', 'incentive.earning.adjustment'}
        module_models = self.env['ir.model.data'].sudo().search([
            ('module', '=', 'sales_pos_incentive_contests'), ('model', '=', 'ir.model')])
        models = self.env['ir.model'].sudo().browse(module_models.mapped('res_id')).filtered(
            lambda m: not m.transient and m.model not in stand_ins)
        self.assertGreaterEqual(len(models), 6)
        for model in models:
            self.assertTrue(self.env['ir.access'].sudo().search([('model_id', '=', model.id)]), model.model)

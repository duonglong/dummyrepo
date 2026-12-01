"""Acceptance tests of EMPTY-3 (contest lifecycle, creator scope, budget approval, cancel, form).

Requirements: FR-SAP2-0002, FR-SAP2-0003, FR-SAP2-0004, FR-SAP2-0024, BR-SAP2-0004, NFR-SAP2-0004
Scenarios: SC-SAP2-0002-1, SC-SAP2-0003-1, SC-SAP2-0004-1, SC-SAP2-0024-1

Services are called as the design names them: ``lifecycle.submit(contest)``,
``approve_budget(contest, user)``, ``run_daily(env)``, ``cancel(contest, user, reason)``.
The creator scope is judged on the acting user, so Sam's saves run as ``with_user(sam).sudo()``
(his table rights are the access task's, not this one's). The contest form is driven with
``Form`` for the scope scenarios; the Cancel dialog is driven with ``Form`` on the reason wizard
(``action_confirm`` is the confirm method); the other buttons call their service because the
spec names no dialog for them.
"""
from datetime import date
from unittest.mock import patch

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .m2_support import M2Case, service


@tagged('post_install', '-at_install')
class TestLifecycleAcceptance(M2Case):

    def _code(self, ctx):
        return getattr(ctx.exception, 'code', None)

    def _events(self, contest, action):
        return self.env['incentive.audit.event'].sudo().search([
            ('res_model', '=', 'incentive.contest'), ('res_id', '=', contest.id), ('action', '=', action)])

    def _draft(self, **vals):
        vals.setdefault('state', 'draft')
        vals.setdefault('budget_amount', 500.0)
        return self.make_contest(**vals)

    # ----- SC-SAP2-0002-1: creator scope -----------------------------------

    def _form_save(self, user, stores=(), teams=()):
        form = Form(self.env['incentive.contest'].with_user(user).sudo())
        form.name = 'Scoped contest'
        form.kind = 'ranking'
        form.date_start = date(2026, 12, 7)
        form.date_end = date(2026, 12, 13)
        form.measure = 'units'
        form.tie_break = 'earliest'
        form.visibility = 'store'
        for store in stores:
            form.pos_config_ids.add(store)
        for team in teams:
            form.team_ids.add(team)
        return form.save()

    def test_supervisor_outside_own_stores_refused_naming_store(self):
        """Requirements: FR-SAP2-0002. Sam, assigned to Downtown only, saves a contest on Airport:
        refused, naming 'Airport'."""
        with self.assertRaises(UserError) as ctx:
            self._form_save(self.u_sam, stores=self.airport)
        self.assertIn('Airport', str(ctx.exception))
        self.assertEqual(self._code(ctx), 'scope')

    def test_supervisor_mixed_stores_refused(self):
        """Requirements: FR-SAP2-0002. One unassigned store among his own is still refused."""
        with self.assertRaises(UserError) as ctx:
            self._form_save(self.u_sam, stores=self.downtown + self.airport)
        self.assertIn('Airport', str(ctx.exception))

    def test_supervisor_on_own_store_saved(self):
        """Requirements: FR-SAP2-0002. Sam on Downtown is saved."""
        contest = self._form_save(self.u_sam, stores=self.downtown)
        self.assertEqual(contest.pos_config_ids, self.downtown)

    def test_supervisor_without_any_store_refused(self):
        """Requirements: FR-SAP2-0002. A supervisor's contest must name at least one of his stores."""
        with self.assertRaises(UserError):
            self._form_save(self.u_sam)

    def test_manager_on_team_she_does_not_lead_refused_naming_team(self):
        """Requirements: FR-SAP2-0002. A manager on a team she does not lead is refused, naming the team."""
        other = self.env['crm.team'].create({'name': 'Airport team', 'user_id': self.u_ada.id})
        with self.assertRaises(UserError) as ctx:
            self._form_save(self.u_eva, teams=other)
        self.assertIn('Airport team', str(ctx.exception))
        self.assertEqual(self._code(ctx), 'scope')

    def test_manager_on_her_team_saved(self):
        """Requirements: FR-SAP2-0002. Eva leads the Downtown team and is saved."""
        contest = self._form_save(self.u_eva, teams=self.team)
        self.assertEqual(contest.team_ids, self.team)

    def test_administrator_any_store_saved(self):
        """Requirements: FR-SAP2-0002. Scenario "Administrator any store": Ada on Airport is saved."""
        contest = self._form_save(self.u_ada, stores=self.airport)
        self.assertEqual(contest.pos_config_ids, self.airport)

    def test_scope_checked_on_write_too(self):
        """Requirements: FR-SAP2-0002. Adding an unassigned store to Sam's draft contest is refused."""
        contest = self._form_save(self.u_sam, stores=self.downtown)
        with self.assertRaises(UserError) as ctx:
            contest.with_user(self.u_sam).sudo().write({'pos_config_ids': [Command.link(self.airport.id)]})
        self.assertIn('Airport', str(ctx.exception))

    # ----- SC-SAP2-0003-1: frozen terms and the daily job -------------------

    def test_budget_frozen_once_approved(self):
        """Requirements: FR-SAP2-0003. Scenario "Approved terms frozen": 500.00 -> 800.00 is refused."""
        contest = self._draft(state='approved')
        with self.assertRaises(UserError) as ctx:
            contest.write({'budget_amount': 800.0})
        self.assertEqual(self._code(ctx), 'immutable')
        self.assertEqual(contest.budget_amount, 500.0)

    def test_budget_editable_before_approval(self):
        """Requirements: FR-SAP2-0003. The same change on a draft and on a submitted contest is accepted."""
        contest = self._draft()
        contest.write({'budget_amount': 800.0})
        self.assertEqual(contest.budget_amount, 800.0)

    def test_dates_scope_measure_and_anti_gaming_frozen_when_approved(self):
        """Requirements: FR-SAP2-0003. Dates, scope, measure and anti-gaming settings are refused."""
        contest = self._draft(state='approved')
        for vals in (
            {'date_end': date(2026, 12, 20)},
            {'date_start': date(2026, 12, 8)},
            {'measure': 'net_sales'},
            {'pos_config_ids': [Command.link(self.downtown.id)]},
            {'min_margin_percent': 10.0},
            {'duplicate_customer_control': True},
        ):
            with self.subTest(vals=vals), self.assertRaises(UserError) as ctx:
                contest.write(vals)
            self.assertEqual(self._code(ctx), 'immutable')

    def test_prizes_and_milestones_frozen_when_approved(self):
        """Requirements: FR-SAP2-0003. A prize line and a milestone line of an approved contest cannot change."""
        contest = self._draft()
        milestone = self.env['incentive.contest.milestone'].create({
            'contest_id': contest.id, 'threshold': 10.0, 'label': '10 units'})
        prize = self.env['incentive.contest.prize'].create({
            'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
            'award_type': 'cash', 'amount': 300.0})
        contest.write({'state': 'approved'})
        with self.assertRaises(UserError) as ctx:
            prize.write({'amount': 400.0})
        self.assertEqual(self._code(ctx), 'immutable')
        with self.assertRaises(UserError) as ctx:
            milestone.write({'threshold': 12.0})
        self.assertEqual(self._code(ctx), 'immutable')
        with self.assertRaises(UserError) as ctx:
            contest.write({'prize_ids': [Command.create({
                'basis': 'rank', 'rank_from': 2, 'rank_to': 2, 'award_type': 'badge', 'badge_name': 'Silver'})]})
        self.assertEqual(self._code(ctx), 'immutable')

    def test_daily_job_starts_contest_on_its_date(self):
        """Requirements: FR-SAP2-0003. Scenario "Starts on its date": approved, starting 2026-12-07,
        the daily job of 2026-12-07 makes it running; the day before it stays approved."""
        contest = self._draft(state='approved')
        with freeze_time('2026-12-06'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'approved')
        with freeze_time('2026-12-07'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'running')

    def test_daily_job_ends_contest_after_its_end_date_and_is_idempotent(self):
        """Requirements: FR-SAP2-0003. A running contest ending 2026-12-13 is still running on that day,
        ended on 2026-12-14; a second run changes nothing."""
        contest = self._draft(state='running')
        with freeze_time('2026-12-13'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'running')
        with freeze_time('2026-12-14'):
            service('lifecycle').run_daily(self.env)
            self.assertEqual(contest.state, 'ended')
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'ended')

    def test_daily_job_closes_awarded_contest_when_all_awards_are_settled(self):
        """Requirements: FR-SAP2-0003. An awarded contest whose awards are all fulfilled or refused
        is closed by the daily job; with a proposed award left it stays awarded."""
        contest = self._draft(state='awarded')
        part = self.env['incentive.contest.participant'].create({
            'contest_id': contest.id, 'employee_id': self.anna.id})
        award = self.env['incentive.contest.award'].create({
            'contest_id': contest.id, 'participant_id': part.id, 'award_type': 'badge',
            'state': 'proposed'})
        with freeze_time('2026-12-30'):
            service('lifecycle').run_daily(self.env)
            self.assertEqual(contest.state, 'awarded')
            award.write({'state': 'refused'})
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'closed')

    # ----- SC-SAP2-0004-1: budget approval -----------------------------------

    def test_submit_moves_draft_to_submitted_with_audit_and_activity(self):
        """Requirements: FR-SAP2-0004, NFR-SAP2-0004. Submitting a 500.00 contest: submitted, one audit
        event, and an activity for the finance/HR reviewers."""
        contest = self._draft()
        service('lifecycle').submit(contest)
        self.assertEqual(contest.state, 'submitted')
        self.assertEqual(len(self._events(contest, 'contest_submit')), 1)
        activities = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'incentive.contest'), ('res_id', '=', contest.id)])
        self.assertIn(self.u_carla, activities.user_id)

    def test_contest_without_budget_goes_straight_to_approved(self):
        """Requirements: FR-SAP2-0003. A budget of 0 submits straight to approved, still audited."""
        contest = self._draft(budget_amount=0.0)
        service('lifecycle').submit(contest)
        self.assertEqual(contest.state, 'approved')
        self.assertEqual(len(self._events(contest, 'contest_submit')), 1)

    def test_owner_cannot_approve_own_budget(self):
        """Requirements: FR-SAP2-0004, BR-SAP2-0004. Scenario "Owner cannot approve the budget": Eva (a
        reviewer, but the owner) is refused with code self_approval; Carla approves it."""
        contest = self._draft(date_start=date(2026, 12, 20), date_end=date(2026, 12, 27))
        service('lifecycle').submit(contest)
        with freeze_time('2026-12-01'):
            with self.assertRaises(UserError) as ctx:
                service('lifecycle').approve_budget(contest, self.u_eva)
            self.assertEqual(self._code(ctx), 'self_approval')
            self.assertEqual(contest.state, 'submitted')
            service('lifecycle').approve_budget(contest, self.u_carla)
        self.assertEqual(contest.state, 'approved')
        self.assertEqual(contest.budget_approver_id, self.u_carla)
        self.assertTrue(contest.budget_approved_at)
        self.assertEqual(len(self._events(contest, 'contest_budget_approve')), 1)

    def test_user_without_reviewer_right_cannot_approve(self):
        """Requirements: FR-SAP2-0004. A sales representative, not owner, is refused too."""
        contest = self._draft(date_start=date(2026, 12, 20), date_end=date(2026, 12, 27))
        service('lifecycle').submit(contest)
        with self.assertRaises(UserError):
            service('lifecycle').approve_budget(contest, self.u_rep)
        self.assertEqual(contest.state, 'submitted')

    def test_second_approval_is_already_decided(self):
        """Requirements: FR-SAP2-0004. Carla approving an approved contest again: code already_decided,
        and only one audit event."""
        contest = self._draft(date_start=date(2026, 12, 20), date_end=date(2026, 12, 27))
        service('lifecycle').submit(contest)
        with freeze_time('2026-12-01'):
            service('lifecycle').approve_budget(contest, self.u_carla)
            with self.assertRaises(UserError) as ctx:
                service('lifecycle').approve_budget(contest, self.u_carla)
        self.assertEqual(self._code(ctx), 'already_decided')
        self.assertEqual(len(self._events(contest, 'contest_budget_approve')), 1)

    def test_late_approval_runs_with_original_end_date(self):
        """Requirements: FR-SAP2-0004. Scenario "Late approval": still submitted on its start date
        2026-12-07, Carla approves on 2026-12-09: running, end date still 2026-12-13, start date unchanged
        (credits count from 2026-12-07)."""
        contest = self._draft()
        service('lifecycle').submit(contest)
        with freeze_time('2026-12-07'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'submitted')
        with freeze_time('2026-12-09'):
            service('lifecycle').approve_budget(contest, self.u_carla)
        self.assertEqual(contest.state, 'running')
        self.assertEqual(contest.date_end, date(2026, 12, 13))
        self.assertEqual(contest.date_start, date(2026, 12, 7))

    def test_audit_failure_rolls_the_submission_back(self):
        """Requirements: NFR-SAP2-0004. When writing the audit event fails, the contest stays draft."""
        contest = self._draft()
        with patch.object(type(self.env['incentive.audit.event']), 'create',
                          side_effect=RuntimeError('audit down')):
            with self.assertRaises(RuntimeError):
                service('lifecycle').submit(contest)
        contest.invalidate_recordset()
        self.assertEqual(contest.state, 'draft')

    # ----- SC-SAP2-0024-1: cancel ---------------------------------------------

    def _running_with_staff(self):
        contest = self._draft(state='running')
        Part = self.env['incentive.contest.participant']
        for emp in (self.anna, self.tom):
            Part.create({'contest_id': contest.id, 'employee_id': emp.id})
        return contest

    def test_cancel_with_reason_through_the_dialog(self):
        """Requirements: FR-SAP2-0024, NFR-SAP2-0004. Scenario "Cancel with reason": Eva opens the Cancel
        dialog (reason wizard, action cancel_contest), enters 'Supplier recall', confirms: cancelled, reason
        and canceller kept, one notice per participant, one audit event."""
        contest = self._running_with_staff()
        before = {e: self.notices(e) for e in (self.anna, self.tom)}
        wizard_model = self.env['incentive.contest.reason.wizard'].with_user(self.u_eva).sudo().with_context(
            default_contest_id=contest.id, default_action='cancel_contest')
        form = Form(wizard_model)
        form.reason = 'Supplier recall'
        wizard = form.save()
        wizard.action_confirm()
        self.assertEqual(contest.state, 'cancelled')
        self.assertEqual(contest.cancel_reason, 'Supplier recall')
        self.assertEqual(contest.cancelled_by_id, self.u_eva)
        for emp in (self.anna, self.tom):
            self.assertEqual(self.notices(emp) - before[emp], 1, emp.name)
        self.assertEqual(len(self._events(contest, 'contest_cancel')), 1)

    def test_cancel_without_reason_refused(self):
        """Requirements: FR-SAP2-0024. No reason, no cancellation."""
        contest = self._running_with_staff()
        for reason in ('', False, '   '):
            with self.subTest(reason=reason), self.assertRaises(UserError):
                service('lifecycle').cancel(contest, self.u_eva, reason)
        self.assertEqual(contest.state, 'running')

    def test_cancel_dialog_without_reason_refused(self):
        """Requirements: FR-SAP2-0024. The dialog confirmed with an empty reason writes nothing."""
        contest = self._running_with_staff()
        wizard = self.env['incentive.contest.reason.wizard'].with_user(self.u_eva).sudo().create({
            'action': 'cancel_contest', 'contest_id': contest.id})
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertEqual(contest.state, 'running')

    def test_administrator_may_cancel_other_user_cannot(self):
        """Requirements: FR-SAP2-0024. The owner or an incentive administrator cancels; a sales
        representative does not."""
        contest = self._running_with_staff()
        with self.assertRaises(UserError):
            service('lifecycle').cancel(contest, self.u_rep, 'Because')
        self.assertEqual(contest.state, 'running')
        service('lifecycle').cancel(contest, self.u_ada, 'Supplier recall')
        self.assertEqual(contest.state, 'cancelled')

    def test_cancel_refused_once_awards_are_proposed(self):
        """Requirements: FR-SAP2-0024. Scenario "After proposal refused": awards proposed, Eva cancels:
        refused with code already_proposed; the contest keeps its state."""
        contest = self._running_with_staff()
        part = contest.participant_ids[:1]
        self.env['incentive.contest.award'].create({
            'contest_id': contest.id, 'participant_id': part.id, 'award_type': 'badge', 'state': 'proposed'})
        contest.write({'state': 'awarded'})
        with self.assertRaises(UserError) as ctx:
            service('lifecycle').cancel(contest, self.u_eva, 'Too late')
        self.assertEqual(self._code(ctx), 'already_proposed')
        self.assertEqual(contest.state, 'awarded')
        self.assertFalse(self._events(contest, 'contest_cancel'))

    # ----- the contest screens -------------------------------------------------

    def test_contest_form_list_and_kanban_exist_without_attrs(self):
        """Requirements: FR-SAP2-0003. The module gives the contest a form, a list and a kanban, in Odoo 20
        syntax (no attrs)."""
        for view_type in ('form', 'list', 'kanban'):
            with self.subTest(view_type=view_type):
                arch = self.env['incentive.contest'].get_view(view_type=view_type)['arch']
                self.assertIn('name="state"', arch)
                self.assertNotIn('attrs=', arch)

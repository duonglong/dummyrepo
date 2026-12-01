"""Acceptance tests of EMPTY-6 (milestones once-only and start, milestone and end notices).

Requirements: FR-SAP2-0011
Scenarios: SC-SAP2-0011-1

A notice is a message to the participant's work contact (portal staff without a login receive it
by email). The tests count the messages that reached that contact. Refresh is
``leaderboard.refresh(contest)``, the daily job ``lifecycle.run_daily(env)`` run under a frozen date;
the spec names no dialog for either.
"""
from datetime import date
from unittest.mock import patch

from freezegun import freeze_time

from odoo.tests import tagged

from .m2_support import M2Case, service


@tagged('post_install', '-at_install')
class TestNoticesAcceptance(M2Case):

    def _milestone_contest(self, **vals):
        contest = self.make_contest(**vals)
        self.env['incentive.contest.milestone'].create({
            'contest_id': contest.id, 'threshold': 10.0, 'label': '10 units'})
        return contest

    def _staff(self, contest, *employees):
        for emp in employees:
            self.env['incentive.contest.participant'].create({'contest_id': contest.id, 'employee_id': emp.id})

    # ----- SC-SAP2-0011-1 milestone once -------------------------------------------

    def test_milestone_notice_once_across_drop_and_rise(self):
        """Requirements: FR-SAP2-0011. Scenario "Milestone once": a milestone at 10 units; Anna reaches 10,
        a return brings her to 9 and she reaches 10 again: exactly one milestone notice for 10 units."""
        contest = self._milestone_contest()
        before = self.notices(self.anna)
        self.credit(self.anna, quantity=10)
        self.refresh(contest)
        self.assertEqual(self.notices(self.anna) - before, 1)
        self.credit(self.anna, quantity=-1)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 9)
        self.credit(self.anna, quantity=1)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 10)
        self.assertEqual(self.notices(self.anna) - before, 1)
        row = self.row(contest, self.anna)
        self.assertEqual(row.milestone_reached_ids, contest.milestone_ids)
        self.assertEqual(row.last_milestone_id, contest.milestone_ids)

    def test_milestone_notice_only_for_who_passed_it(self):
        """Requirements: FR-SAP2-0011. Tom at 5 units gets no milestone notice."""
        contest = self._milestone_contest()
        before = self.notices(self.tom)
        self.credit(self.anna, quantity=10)
        self.credit(self.tom, quantity=5)
        self.refresh(contest)
        self.assertEqual(self.notices(self.tom), before)
        self.assertFalse(self.row(contest, self.tom).milestone_reached_ids)

    def test_two_refreshes_at_the_same_measure_send_one_notice(self):
        """Requirements: FR-SAP2-0011. A second refresh at the same measure sends nothing."""
        contest = self._milestone_contest()
        before = self.notices(self.anna)
        self.credit(self.anna, quantity=10)
        self.refresh(contest)
        self.refresh(contest)
        self.assertEqual(self.notices(self.anna) - before, 1)

    def test_milestone_notice_failure_does_not_block_refresh(self):
        """Requirements: FR-SAP2-0011. When sending fails, the refresh still succeeds, the row is ranked
        and the error is logged."""
        contest = self._milestone_contest()
        self.credit(self.anna, quantity=10)
        path = 'odoo.addons.mail.models.mail_thread.MailThread.message_notify'
        with patch(path, side_effect=RuntimeError('mail down')), self.assertLogs(level='ERROR'):
            stats = self.refresh(contest)
        self.assertEqual(stats.participants, 1)
        self.assertEqual(self.row(contest, self.anna).rank, 1)

    # ----- start and end notices -----------------------------------------------------

    def test_start_notice_once_per_participant(self):
        """Requirements: FR-SAP2-0011. An approved contest starting 2026-12-07 turns running on the daily
        job of that day: each participant gets one 'started' notice; running the job twice adds none."""
        contest = self.make_contest(state='approved')
        self._staff(contest, self.anna, self.tom)
        before = {e: self.notices(e) for e in (self.anna, self.tom)}
        with freeze_time('2026-12-07'):
            service('lifecycle').run_daily(self.env)
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'running')
        for emp in (self.anna, self.tom):
            self.assertEqual(self.notices(emp) - before[emp], 1, emp.name)

    def test_start_notice_without_participants_is_no_error(self):
        """Requirements: FR-SAP2-0011. A contest with no participant known yet starts without notice or error."""
        contest = self.make_contest(state='approved')
        with freeze_time('2026-12-07'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'running')

    def test_end_notice_once_per_participant(self):
        """Requirements: FR-SAP2-0011. A running contest ending 2026-12-13 turns ended on 2026-12-14: one
        'ended' notice per participant, and none from a second run."""
        contest = self.make_contest(state='running')
        self._staff(contest, self.anna, self.tom)
        before = {e: self.notices(e) for e in (self.anna, self.tom)}
        with freeze_time('2026-12-14'):
            service('lifecycle').run_daily(self.env)
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'ended')
        for emp in (self.anna, self.tom):
            self.assertEqual(self.notices(emp) - before[emp], 1, emp.name)

    def test_daily_job_survives_a_mail_failure(self):
        """Requirements: FR-SAP2-0011. A failing message does not stop the contest from turning running."""
        contest = self.make_contest(state='approved')
        self._staff(contest, self.anna)
        path = 'odoo.addons.mail.models.mail_thread.MailThread.message_notify'
        with freeze_time('2026-12-07'), patch(path, side_effect=RuntimeError('mail down')), \
                self.assertLogs(level='ERROR'):
            service('lifecycle').run_daily(self.env)
        self.assertEqual(contest.state, 'running')

    def test_notice_goes_to_the_work_contact(self):
        """Requirements: FR-SAP2-0011. Staff without a login receive the notice through their work contact."""
        self.assertTrue(self.anna.work_contact_id)
        self.assertFalse(self.anna.user_id)
        contest = self.make_contest(state='approved')
        self._staff(contest, self.anna)
        msgs_before = self.env['mail.message'].sudo().search([('partner_ids', 'in', self.anna.work_contact_id.ids)])
        with freeze_time('2026-12-07'):
            service('lifecycle').run_daily(self.env)
        new = self.env['mail.message'].sudo().search(
            [('partner_ids', 'in', self.anna.work_contact_id.ids)]) - msgs_before
        self.assertEqual(len(new), 1)
        self.assertEqual(new.partner_ids, self.anna.work_contact_id)

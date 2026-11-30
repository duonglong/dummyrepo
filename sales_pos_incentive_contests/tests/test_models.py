from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import ContestCase


@tagged('post_install', '-at_install')
class TestContestModels(ContestCase):
    """Requirements: FR-SAP2-0001, FR-SAP2-0016, FR-SAP2-0023, FR-SAP2-0025, NFR-SAP2-0005."""

    def test_contest_defaults(self):
        """Requirements: FR-SAP2-0001. A new contest is a draft owned by the creator, in the contest currency."""
        contest = self.make_contest()
        self.assertEqual(contest.state, 'draft')
        self.assertEqual(contest.owner_id, self.env.user)
        self.assertEqual(contest.company_id, self.company)
        self.assertEqual(contest.currency_id, self.company.currency_id)
        self.assertTrue(contest.exclude_returns)

    def test_awards_open_after_grace(self):
        """Requirements: FR-SAP2-0001. Awards open the day after end date plus grace days."""
        contest = self.make_contest(return_grace_days=0)
        self.assertEqual(contest.awards_open_date, date(2026, 12, 14))
        contest.return_grace_days = 14
        self.assertEqual(contest.awards_open_date, date(2026, 12, 28))

    def test_secondary_tie_break_needs_measure(self):
        """Requirements: FR-SAP2-0001. A secondary tie-break without its measure is refused."""
        with self.assertRaisesRegex(Exception, 'secondary measure'):
            self.make_contest(tie_break='secondary')
        self.assertTrue(self.make_contest(tie_break='secondary', secondary_measure='net_sales'))

    def test_overlay_needs_mode(self):
        """Requirements: FR-SAP2-0001. An overlay without a pay mode is refused."""
        with self.assertRaisesRegex(Exception, 'overlay pays'):
            self.make_contest(kind='overlay')

    def test_budget_and_margin_limits(self):
        """Requirements: FR-SAP2-0001. Negative budget and margin above 100 are refused; the limits are accepted."""
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self.make_contest(budget_amount=-1)
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self.make_contest(min_margin_percent=100.01)
        self.assertTrue(self.make_contest(budget_amount=0, min_margin_percent=100))

    def test_prize_cost_ignores_points_and_badges(self):
        """Requirements: FR-SAP2-0016. Points and badges cost nothing; ranks multiply the cost."""
        contest = self.make_contest()
        Prize = self.env['incentive.contest.prize']
        Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 2,
                      'award_type': 'points', 'points': 10})
        Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 3, 'rank_to': 5,
                      'award_type': 'non_cash', 'cost_value': 20.0})
        self.assertEqual(contest.max_rank_prize_cost, 60.0)

    def test_approved_cost_counts_approved_and_fulfilled_awards(self):
        """Requirements: FR-SAP2-0016. Only approved and fulfilled awards use the budget."""
        contest = self.make_contest(budget_amount=500.0)
        part = self.env['incentive.contest.participant'].create(
            {'contest_id': contest.id, 'employee_id': self.anna.id})
        Award = self.env['incentive.contest.award']
        vals = {'contest_id': contest.id, 'participant_id': part.id, 'award_type': 'cash'}
        Award.create(dict(vals, state='approved', cost_value=200.0))
        self.assertEqual(contest.approved_cost, 200.0)
        self.assertEqual(contest.remaining_budget, 300.0)
        # a proposed award does not use the budget yet
        part2 = self.env['incentive.contest.participant'].create(
            {'contest_id': contest.id, 'employee_id': self.tom.id})
        Award.create(dict(vals, participant_id=part2.id, state='proposed', cost_value=100.0))
        self.assertEqual(contest.approved_cost, 200.0)

    def test_copy_keeps_prize_of_milestone(self):
        """Requirements: FR-SAP2-0023. A copied milestone prize points at the copied milestone."""
        contest = self.make_contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': contest.id, 'threshold': 10, 'label': 'Ten'})
        self.env['incentive.contest.prize'].create(
            {'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
             'award_type': 'badge', 'badge_name': 'Star'})
        new = contest.copy()
        self.assertEqual(new.state, 'draft')
        self.assertEqual(len(new.milestone_ids), 1)
        self.assertEqual(len(new.prize_ids), 1)
        self.assertEqual(new.prize_ids.milestone_id, new.milestone_ids)
        self.assertNotEqual(new.milestone_ids, milestone)

    def test_copy_keeps_rank_prizes(self):
        """Requirements: FR-SAP2-0016. SC-SAP2-0016-1 table (rank and milestone prizes) is duplicated."""
        contest = self.make_contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': contest.id, 'threshold': 10, 'label': 'Ten'})
        Prize = self.env['incentive.contest.prize']
        Prize.create([
            {'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
             'award_type': 'cash', 'amount': 200.0},
            {'contest_id': contest.id, 'basis': 'rank', 'rank_from': 2, 'rank_to': 3,
             'award_type': 'non_cash', 'cost_value': 50.0},
            {'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
             'award_type': 'badge', 'badge_name': 'Phone star'},
        ])
        new = contest.copy()
        self.assertEqual(len(new.prize_ids), 3)
        self.assertEqual(new.max_rank_prize_cost, 300.0)
        self.assertEqual(new.prize_ids.filtered(lambda p: p.basis == 'milestone').milestone_id, new.milestone_ids)

    def test_milestone_cannot_move_from_its_prize(self):
        """Requirements: FR-SAP2-0016. Moving a milestone to another contest is refused while a prize hangs on it."""
        contest, other = self.make_contest(), self.make_contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': contest.id, 'threshold': 5, 'label': 'Five'})
        self.env['incentive.contest.prize'].create(
            {'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
             'award_type': 'badge', 'badge_name': 'Star'})
        with self.assertRaises(ValidationError):
            milestone.contest_id = other

    def test_prize_milestone_of_other_contest_refused(self):
        """Requirements: FR-SAP2-0016. A prize cannot hang on a milestone of another contest."""
        contest, other = self.make_contest(), self.make_contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': other.id, 'threshold': 5, 'label': 'Five'})
        with self.assertRaises(ValidationError):
            self.env['incentive.contest.prize'].create(
                {'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
                 'award_type': 'badge', 'badge_name': 'Star'})

    def test_unlink_draft_with_milestone_prize(self):
        """Requirements: FR-SAP2-0023. An unused draft holding a milestone prize is deleted."""
        contest = self.make_contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': contest.id, 'threshold': 10, 'label': 'Ten'})
        prize = self.env['incentive.contest.prize'].create(
            {'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
             'award_type': 'badge', 'badge_name': 'Star'})
        contest.unlink()
        self.assertFalse(prize.exists() or milestone.exists())

    def test_unlink_refusal_names_archive_or_cancel(self):
        """Requirements: FR-SAP2-0023. Deleting a used contest offers archive or cancel."""
        contest = self.make_contest(state='ended')
        with self.assertRaisesRegex(UserError, 'Archive or cancel'):
            contest.unlink()

    def test_participant_entry_never_deleted(self):
        """Requirements: FR-SAP2-0023. Participants and excluded-sale entries refuse deletion."""
        contest = self.make_contest()
        part = self.env['incentive.contest.participant'].create(
            {'contest_id': contest.id, 'employee_id': self.anna.id})
        with self.assertRaises(UserError):
            part.unlink()
        credit = self.env['incentive.credit'].create({})
        entry = self.env['incentive.contest.entry'].create({
            'contest_id': contest.id, 'participant_id': part.id, 'credit_id': credit.id,
            'excluded_reason': 'margin'})
        with self.assertRaises(UserError):
            entry.unlink()

    def test_milestone_prize_needs_milestone(self):
        """Requirements: FR-SAP2-0016. A milestone prize without a milestone is refused."""
        contest = self.make_contest()
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self.env['incentive.contest.prize'].create(
                {'contest_id': contest.id, 'basis': 'milestone', 'award_type': 'badge'})

    def test_adjustment_award_link_unique(self):
        """Requirements: FR-SAP2-0016. A second adjustment cannot pay the same award."""
        contest = self.make_contest()
        part = self.env['incentive.contest.participant'].create(
            {'contest_id': contest.id, 'employee_id': self.anna.id})
        award = self.env['incentive.contest.award'].create(
            {'contest_id': contest.id, 'participant_id': part.id, 'award_type': 'cash'})
        Adjustment = self.env['incentive.earning.adjustment']
        Adjustment.create({'contest_award_id': award.id})
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            Adjustment.create({'contest_award_id': award.id})

    def test_company_of_contest_follows_links(self):
        """Requirements: FR-SAP2-0025. Children carry the contest's company; a foreign employee is refused."""
        contest = self.make_contest()
        part = self.env['incentive.contest.participant'].create(
            {'contest_id': contest.id, 'employee_id': self.anna.id})
        self.assertEqual(part.company_id, contest.company_id)
        foreign = self.env['hr.employee'].create({'name': 'Zed', 'company_id': self.company_b.id})
        with self.assertRaises(UserError):
            self.env['incentive.contest.participant'].create(
                {'contest_id': contest.id, 'employee_id': foreign.id})

    def test_milestone_and_prize_follow_contest_unlink(self):
        """Requirements: FR-SAP2-0023. Deleting an unused draft deletes its terms with it."""
        contest = self.make_contest(
            pos_config_ids=[Command.set(self.store.ids)],
            milestone_ids=[Command.create({'threshold': 5, 'label': 'Five'})])
        milestone = contest.milestone_ids
        contest.unlink()
        self.assertFalse(milestone.exists())

    def test_other_company_team_refused(self):
        """Requirements: FR-SAP2-0025. A sales team of another company cannot be linked to the contest."""
        contest = self.make_contest()
        foreign = self.env['crm.team'].create({'name': 'Elsewhere team', 'company_id': self.company_b.id})
        with self.assertRaises(UserError):
            contest.write({'team_ids': [Command.link(foreign.id)]})

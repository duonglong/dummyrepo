"""Acceptance tests of EMPTY-1 (data models of the contest suite).

Requirements: FR-SAP2-0001, FR-SAP2-0016, FR-SAP2-0023, FR-SAP2-0025
Scenarios: SC-SAP2-0001-1, SC-SAP2-0016-1, SC-SAP2-0023-1

The spec names no form or dialog for these steps, so each test drives the
model (create / write / unlink); the form layout is left to the UI task.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestContestModelsAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': 'Other Co B'})
        cls.store = cls.env['pos.config'].create({'name': 'Downtown'})
        cls.team = cls.env['crm.team'].create({'name': 'Downtown team'})
        cls.categ = cls.env['product.category'].create({'name': 'Premium phones'})
        cls.anna = cls.env['hr.employee'].create({'name': 'Anna'})
        cls.dana = cls.env['hr.employee'].create({'name': 'Dana'})

    def _contest(self, **vals):
        base = {
            'name': 'Phone week',
            'kind': 'ranking',
            'date_start': date(2026, 12, 7),
            'date_end': date(2026, 12, 13),
            'measure': 'units',
            'tie_break': 'earliest',
            'visibility': 'store',
            'company_id': self.company.id,
        }
        base.update(vals)
        return self.env['incentive.contest'].create(base)

    def _participant(self, contest, employee):
        return self.env['incentive.contest.participant'].create({
            'contest_id': contest.id, 'employee_id': employee.id})

    def _award(self, contest, participant, prize=None, **vals):
        base = {
            'contest_id': contest.id, 'participant_id': participant.id,
            'award_type': 'points', 'state': 'proposed',
        }
        if prize:
            base['prize_id'] = prize.id
        base.update(vals)
        return self.env['incentive.contest.award'].create(base)

    # SC-SAP2-0001-1
    def test_store_contest_saved_in_draft(self):
        """Requirements: FR-SAP2-0001. Scenario: Store contest on premium phones."""
        contest = self._contest(
            pos_config_ids=[Command.set(self.store.ids)],
            product_categ_ids=[Command.set(self.categ.ids)])
        self.assertEqual(contest.state, 'draft')
        self.assertEqual(contest.name, 'Phone week')
        self.assertEqual(contest.kind, 'ranking')
        self.assertEqual(contest.date_start, date(2026, 12, 7))
        self.assertEqual(contest.date_end, date(2026, 12, 13))
        self.assertEqual(contest.pos_config_ids, self.store)
        self.assertEqual(contest.product_categ_ids, self.categ)
        self.assertEqual(contest.measure, 'units')
        self.assertEqual(contest.visibility, 'store')
        self.assertEqual(contest.tie_break, 'earliest')
        self.assertEqual(contest.currency_id, self.company.currency_id)
        self.assertEqual(contest.return_grace_days, 14)
        self.assertEqual(contest.awards_open_date, date(2026, 12, 28))

    # SC-SAP2-0001-1 (second part)
    def test_end_before_start_refused(self):
        """Requirements: FR-SAP2-0001. Scenario: End before start refused."""
        with self.assertRaisesRegex(ValidationError, 'end date cannot be before the start date'):
            self._contest(date_end=date(2026, 12, 1))
        contest = self._contest()
        with self.assertRaisesRegex(ValidationError, 'end date cannot be before the start date'):
            contest.write({'date_end': date(2026, 12, 1)})

    def test_end_equal_start_accepted(self):
        """Requirements: FR-SAP2-0001. Boundary: end == start is accepted."""
        contest = self._contest(date_end=date(2026, 12, 7))
        self.assertEqual(contest.date_end, contest.date_start)

    def test_milestone_constraints(self):
        """Requirements: FR-SAP2-0001. Threshold must be > 0 and unique per contest."""
        contest = self._contest()
        Milestone = self.env['incentive.contest.milestone']
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            Milestone.create({'contest_id': contest.id, 'threshold': 0, 'label': 'Zero'})
        Milestone.create({'contest_id': contest.id, 'threshold': 10, 'label': 'Ten'})
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            Milestone.create({'contest_id': contest.id, 'threshold': 10, 'label': 'Ten again'})

    def test_participant_has_no_monetary_field(self):
        """Requirements: BR-SAP2-0001 via FR-SAP2-0001. The leaderboard row holds no money."""
        fields_ = self.env['incentive.contest.participant']._fields
        self.assertIn('measure_value', fields_)
        self.assertEqual([n for n, f in fields_.items() if f.type == 'monetary'], [])

    def test_participant_unique_per_contest(self):
        """Requirements: FR-SAP2-0001. One row per employee and contest."""
        contest = self._contest()
        self._participant(contest, self.anna)
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self._participant(contest, self.anna)

    # SC-SAP2-0016-1
    def test_prize_table(self):
        """Requirements: FR-SAP2-0016. Scenario: Prize table, three prizes and cost at most 300.00."""
        contest = self._contest()
        milestone = self.env['incentive.contest.milestone'].create(
            {'contest_id': contest.id, 'threshold': 10, 'label': '10 units'})
        Prize = self.env['incentive.contest.prize']
        Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
                      'award_type': 'cash', 'amount': 200.0})
        Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 2, 'rank_to': 3,
                      'award_type': 'non_cash', 'cost_value': 50.0})
        Prize.create({'contest_id': contest.id, 'basis': 'milestone', 'milestone_id': milestone.id,
                      'award_type': 'badge', 'badge_name': 'Phone star'})
        self.assertEqual(len(contest.prize_ids), 3)
        self.assertEqual(contest.max_rank_prize_cost, 300.0)

    def test_prize_constraints(self):
        """Requirements: FR-SAP2-0016. rank_to < rank_from and cash without amount are refused."""
        contest = self._contest()
        Prize = self.env['incentive.contest.prize']
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 3, 'rank_to': 2,
                          'award_type': 'badge', 'badge_name': 'x'})
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
                          'award_type': 'cash'})
        # boundary: rank_to == rank_from is accepted
        prize = Prize.create({'contest_id': contest.id, 'basis': 'rank', 'rank_from': 2, 'rank_to': 2,
                              'award_type': 'cash', 'amount': 10.0})
        self.assertTrue(prize)

    # SC-SAP2-0023-1
    def test_unused_draft_deleted(self):
        """Requirements: FR-SAP2-0023. Scenario: Unused draft deleted."""
        contest = self._contest()
        contest_id = contest.id
        contest.unlink()
        self.assertFalse(self.env['incentive.contest'].search([('id', '=', contest_id)]))

    def test_used_contest_refused(self):
        """Requirements: FR-SAP2-0023. Scenario: Used contest refused, archive or cancel offered."""
        contest = self._contest(state='running')
        self._participant(contest, self.anna)
        with self.assertRaisesRegex(Exception, 'Archive or cancel'):
            contest.unlink()
        self.assertTrue(contest.exists())

    def test_draft_with_participant_refused(self):
        """Requirements: FR-SAP2-0023. A draft that has participants is not unused."""
        contest = self._contest()
        self._participant(contest, self.anna)
        with self.assertRaisesRegex(Exception, 'Archive or cancel'):
            contest.unlink()

    def test_award_never_deleted(self):
        """Requirements: FR-SAP2-0023. Awards are never deleted."""
        contest = self._contest(state='awarded')
        award = self._award(contest, self._participant(contest, self.dana))
        with self.assertRaises(Exception):
            award.unlink()
        self.assertTrue(award.exists())

    def test_copy_gives_clean_draft(self):
        """Requirements: FR-SAP2-0023. A copy is a draft without participants, entries or awards."""
        contest = self._contest(state='awarded')
        self._award(contest, self._participant(contest, self.dana))
        new = contest.copy()
        self.assertEqual(new.state, 'draft')
        self.assertFalse(new.participant_ids)
        self.assertFalse(new.award_ids)
        self.assertFalse(new.entry_ids)
        self.assertFalse(new.budget_approver_id)

    def test_second_award_unique_until_cancelled(self):
        """Requirements: FR-SAP2-0016. One live award per contest, participant and prize."""
        contest = self._contest(state='ended')
        prize = self.env['incentive.contest.prize'].create(
            {'contest_id': contest.id, 'basis': 'rank', 'rank_from': 1, 'rank_to': 1,
             'award_type': 'points', 'points': 5})
        part = self._participant(contest, self.dana)
        first = self._award(contest, part, prize)
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self._award(contest, part, prize)
        first.write({'state': 'cancelled'})
        self.assertTrue(self._award(contest, part, prize))

    # FR-SAP2-0025 (data side)
    def test_other_company_link_refused(self):
        """Requirements: FR-SAP2-0025. A link to a record of another company is refused."""
        contest = self._contest()
        # A pos.config of company B cannot be created from company A (native POS
        # refuses), so a crm.team of company B stands for the foreign record.
        foreign = self.env['crm.team'].create({'name': 'Elsewhere', 'company_id': self.company_b.id})
        with self.assertRaises((UserError, ValidationError, AccessError)):
            contest.write({'team_ids': [Command.link(foreign.id)]})

    def test_extensions_of_main_app(self):
        """Requirements: FR-SAP2-0016. Adjustment link and the seven audit actions exist."""
        self.assertIn('contest_award_id', self.env['incentive.earning.adjustment']._fields)
        selection = dict(self.env['incentive.audit.event']._fields['action'].selection)
        for key in ('contest_submit', 'contest_budget_approve', 'contest_award_propose',
                    'contest_award_approve', 'contest_award_refuse', 'contest_award_fulfil',
                    'contest_cancel'):
            self.assertIn(key, selection)

"""Acceptance tests of EMPTY-4 (leaderboard refresh: measures, participants, ranking, tie-break).

Requirements: FR-SAP2-0005, FR-SAP2-0006, FR-SAP2-0007, FR-SAP2-0008, FR-SAP2-0009, BR-SAP2-0001
Scenarios: SC-SAP2-0005-1, SC-SAP2-0006-1, SC-SAP2-0007-1, SC-SAP2-0008-1, SC-SAP2-0009-1 (viewer lists)

The refresh is ``leaderboard.refresh(contest)`` returning stats with ``participants``, ``excluded``
and ``skipped_locked``. The spec names no form or dialog for it (the Refresh button calls this
service, the button itself is the build's), so the tests call the service. Credits are main-app
records made through the registry. Rank, measure and viewers are read from the participant rows.
"""
from datetime import date

from odoo import Command
from odoo.tests import tagged

from .m2_support import M2Case


@tagged('post_install', '-at_install')
class TestLeaderboardAcceptance(M2Case):

    def _ranks(self, contest):
        return {p.employee_id: p.rank for p in contest.participant_ids}

    # ----- SC-SAP2-0007-1 ranking ---------------------------------------------

    def test_ranking_by_measure_highest_first(self):
        """Requirements: FR-SAP2-0007. Scenario "Ranking": Anna 12 units, Tom 9, Dana 15: Dana rank 1,
        Anna 2, Tom 3; the measure is stored on each row."""
        contest = self.make_contest()
        for emp, units in ((self.anna, 12), (self.tom, 9), (self.dana, 15)):
            self.credit(emp, quantity=units)
        stats = self.refresh(contest)
        self.assertEqual(stats.participants, 3)
        ranks = self._ranks(contest)
        self.assertEqual((ranks[self.dana], ranks[self.anna], ranks[self.tom]), (1, 2, 3))
        self.assertEqual(self.row(contest, self.dana).measure_value, 15)
        self.assertEqual(contest.participant_count, 3)
        self.assertTrue(contest.last_refresh_at)

    def test_refresh_twice_gives_identical_rows(self):
        """Requirements: FR-SAP2-0007. Two refreshes in sequence leave the same rows and values."""
        contest = self.make_contest()
        for emp, units in ((self.anna, 12), (self.tom, 9)):
            self.credit(emp, quantity=units)
        self.refresh(contest)
        first = {(p.id, p.employee_id.id, p.measure_value, p.rank) for p in contest.participant_ids}
        self.refresh(contest)
        second = {(p.id, p.employee_id.id, p.measure_value, p.rank) for p in contest.participant_ids}
        self.assertEqual(first, second)

    def test_leaderboard_frozen_once_awarded(self):
        """Requirements: FR-SAP2-0007. A refresh of an awarded contest changes nothing."""
        contest = self.make_contest()
        self.credit(self.anna, quantity=5)
        self.refresh(contest)
        contest.write({'state': 'awarded'})
        self.credit(self.anna, quantity=7)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 5)

    def test_cancelled_contest_measure_stops(self):
        """Requirements: FR-SAP2-0005, FR-SAP2-0024. A cancelled contest is not measured any more."""
        contest = self.make_contest()
        self.credit(self.anna, quantity=5)
        self.refresh(contest)
        contest.write({'state': 'cancelled'})
        self.credit(self.anna, quantity=7)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 5)

    # ----- SC-SAP2-0008-1 tie-break -------------------------------------------

    def test_tie_earliest_to_reach_ranks_first(self):
        """Requirements: FR-SAP2-0008. Scenario "Earliest to reach": Anna and Tom both at 12 units, Anna
        reached 12 on 2026-12-10 and Tom on 2026-12-11: Anna above Tom."""
        contest = self.make_contest(tie_break='earliest')
        self.credit(self.tom, quantity=12, day=date(2026, 12, 11))
        self.credit(self.anna, quantity=12, day=date(2026, 12, 10))
        self.refresh(contest)
        ranks = self._ranks(contest)
        self.assertLess(ranks[self.anna], ranks[self.tom])
        self.assertEqual(self.row(contest, self.anna).reached_on, date(2026, 12, 10))
        self.assertEqual(self.row(contest, self.tom).reached_on, date(2026, 12, 11))

    def test_tie_secondary_measure_higher_ranks_first(self):
        """Requirements: FR-SAP2-0008. Secondary tie-break: same 12 units, Tom's net sales 500.00 against
        Anna's 300.00: Tom above Anna."""
        contest = self.make_contest(tie_break='secondary', secondary_measure='net_sales')
        self.credit(self.anna, quantity=12, net=300.0)
        self.credit(self.tom, quantity=12, net=500.0)
        self.refresh(contest)
        ranks = self._ranks(contest)
        self.assertLess(ranks[self.tom], ranks[self.anna])
        self.assertEqual(self.row(contest, self.tom).secondary_value, 500.0)

    def test_tie_shared_rank_competition_numbering(self):
        """Requirements: FR-SAP2-0008. Scenario "Shared rank": both at 12 units have rank 1 and the next
        participant (9 units) rank 3."""
        contest = self.make_contest(tie_break='shared')
        self.credit(self.anna, quantity=12)
        self.credit(self.tom, quantity=12)
        self.credit(self.dana, quantity=9)
        self.refresh(contest)
        ranks = self._ranks(contest)
        self.assertEqual((ranks[self.anna], ranks[self.tom], ranks[self.dana]), (1, 1, 3))

    # ----- SC-SAP2-0005-1 measures ----------------------------------------------

    def test_line_credited_under_two_plans_counts_once(self):
        """Requirements: FR-SAP2-0005. Scenario "Line counted once across two plans": Anna credited on line
        L1 of 2 phones under plan A at 100% and plan B at 50%: her units are 2, not 3 or 4."""
        contest = self.make_contest()
        line = self.sale_line(qty=2.0)
        self.credit(self.anna, quantity=2, line=line, share=100.0)
        self.credit(self.anna, quantity=2, line=line, share=50.0, version=self.second_plan_version())
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 2)

    def test_foreign_currency_credit_converted_at_odoo_rate_on_credit_date(self):
        """Requirements: FR-SAP2-0005. Scenario "Foreign currency credit": a contest in EUR and a credit
        of 1000.00 USD dated 2026-12-08 with Odoo's EUR rate 0.92 (USD 1.0): the measure adds 920.00 EUR.
        A rate of another day does not apply."""
        usd, eur = self.env.ref('base.USD'), self.env.ref('base.EUR')
        (usd | eur).write({'active': True})
        Rate = self.env['res.currency.rate']
        for cur, day, rate in ((usd, '2026-12-08', 1.0), (eur, '2026-12-08', 0.92),
                               (usd, '2026-12-01', 1.0), (eur, '2026-12-01', 0.5)):
            Rate.create({'currency_id': cur.id, 'name': day, 'rate': rate, 'company_id': self.company.id})
        contest = self.make_contest(measure='net_sales', currency_id=eur.id)
        self.credit(self.anna, net=1000.0, currency=usd, day=date(2026, 12, 8))
        self.refresh(contest)
        self.assertAlmostEqual(self.row(contest, self.anna).measure_value, 920.0, places=2)

    def test_excluded_credit_adds_nothing(self):
        """Requirements: FR-SAP2-0005. Scenario "Excluded credit ignored": a credit marked excluded as a
        training till adds nothing; another counts."""
        contest = self.make_contest()
        self.credit(self.anna, quantity=3, excluded_reason='training')
        self.credit(self.anna, quantity=4)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 4)

    def test_only_credits_within_contest_dates_count(self):
        """Requirements: FR-SAP2-0005. Credits on the start and end dates count, the days around do not."""
        contest = self.make_contest()
        for day, qty in ((date(2026, 12, 6), 100), (date(2026, 12, 7), 1), (date(2026, 12, 13), 2),
                         (date(2026, 12, 14), 200)):
            self.credit(self.anna, quantity=qty, day=day)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 3)

    def test_scope_filters_stores_and_category_children(self):
        """Requirements: FR-SAP2-0005. Scope: only the contest's stores and its product category with its
        children count; empty lists mean no limit."""
        phones = self.env['product.category'].create({'name': 'Phones'})
        premium = self.env['product.category'].create({'name': 'Premium', 'parent_id': phones.id})
        other = self.env['product.category'].create({'name': 'Cables'})
        prod = lambda categ: self.env['product.product'].create({'name': 'P ' + categ.name, 'categ_id': categ.id})
        contest = self.make_contest(
            pos_config_ids=[Command.set(self.downtown.ids)], product_categ_ids=[Command.set(phones.ids)])
        self.credit(self.anna, quantity=1, store=self.downtown, product=prod(phones))
        self.credit(self.anna, quantity=2, store=self.downtown, product=prod(premium))
        self.credit(self.anna, quantity=4, store=self.downtown, product=prod(other))
        self.credit(self.anna, quantity=8, store=self.airport, product=prod(phones))
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 3)

    def test_other_measures_from_the_same_credit_rows(self):
        """Requirements: FR-SAP2-0005. Gross margin sums margin, service attachments count service lines,
        transactions count distinct orders, new customers distinct customers of new-customer lines."""
        lee = self.env['res.partner'].create({'name': 'Lee'})
        self.credit(self.anna, margin=30.0, partner=lee, new_customer=True, is_service=True)
        self.credit(self.anna, margin=20.0)
        measures = {'gross_margin': 50.0, 'service_attachments': 1, 'transactions': 2, 'new_customers': 1}
        for measure, expected in measures.items():
            with self.subTest(measure=measure):
                contest = self.make_contest(measure=measure, name='Contest ' + measure)
                self.refresh(contest)
                self.assertEqual(self.row(contest, self.anna).measure_value, expected)

    # ----- SC-SAP2-0006-1 participants ------------------------------------------

    def test_participant_joins_by_credit(self):
        """Requirements: FR-SAP2-0006. Scenario "Participant joins by credit": Tom has no credit and no row;
        credited on a qualifying line and refreshed, Tom appears."""
        contest = self.make_contest()
        self.credit(self.anna, quantity=1)
        self.refresh(contest)
        self.assertFalse(self.row(contest, self.tom))
        self.credit(self.tom, quantity=2)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.tom).measure_value, 2)

    def test_leaver_keeps_rank_and_is_not_eligible(self):
        """Requirements: FR-SAP2-0006. Scenario "Leaver gets no award": Ben ranks first and his employee
        record is archived: he stays first, marked not eligible (no award goes to him)."""
        contest = self.make_contest()
        self.credit(self.ben, quantity=20)
        self.credit(self.anna, quantity=12)
        self.refresh(contest)
        self.ben.write({'active': False})
        self.refresh(contest)
        row = self.row(contest, self.ben)
        self.assertEqual(row.rank, 1)
        self.assertFalse(row.is_eligible)
        self.assertTrue(self.row(contest, self.anna).is_eligible)

    def test_owner_added_participant_stays_with_no_credit(self):
        """Requirements: FR-SAP2-0006. An employee added by the owner before the end date keeps a row with
        measure 0 through a refresh."""
        contest = self.make_contest()
        self.env['incentive.contest.participant'].create({
            'contest_id': contest.id, 'employee_id': self.lea.id, 'added_manually': True})
        self.credit(self.anna, quantity=3)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.lea).measure_value, 0)
        self.assertEqual(self.row(contest, self.anna).rank, 1)

    def test_employee_tags_limit_participants(self):
        """Requirements: FR-SAP2-0006. With an employee tag on the contest, only tagged employees with
        credit take part."""
        tag = self.env['hr.employee.category'].create({'name': 'Phone sellers'})
        self.anna.write({'category_ids': [Command.link(tag.id)]})
        contest = self.make_contest(employee_category_ids=[Command.set(tag.ids)])
        self.credit(self.anna, quantity=1)
        self.credit(self.tom, quantity=5)
        self.refresh(contest)
        self.assertTrue(self.row(contest, self.anna))
        self.assertFalse(self.row(contest, self.tom))

    def test_participant_store_and_team_are_where_credit_was_earned(self):
        """Requirements: FR-SAP2-0006. The row names the store and team with the largest share of the measure."""
        contest = self.make_contest()
        self.credit(self.anna, quantity=1, store=self.airport)
        self.credit(self.anna, quantity=5, store=self.downtown, team=self.team)
        self.refresh(contest)
        row = self.row(contest, self.anna)
        self.assertEqual(row.pos_config_id, self.downtown)
        self.assertEqual(row.team_id, self.team)

    # ----- SC-SAP2-0009-1 / BR-SAP2-0001 viewers and no money ------------------

    def _viewers(self, contest, employee):
        return self.row(contest, employee).viewer_employee_ids

    def test_store_visibility_viewers_are_store_peers(self):
        """Requirements: FR-SAP2-0009. Store-wide: Anna's row is for Downtown peers (Anna, Tom), not for
        Lea of Airport."""
        contest = self.make_contest(visibility='store')
        self.credit(self.anna, store=self.downtown)
        self.credit(self.tom, store=self.downtown)
        self.credit(self.lea, store=self.airport)
        self.refresh(contest)
        self.assertEqual(self._viewers(contest, self.anna), self.anna + self.tom)
        self.assertEqual(self._viewers(contest, self.lea), self.lea)

    def test_team_visibility_viewers_are_team_peers(self):
        """Requirements: FR-SAP2-0009. Team-only: participants of the same sales team."""
        other_team = self.env['crm.team'].create({'name': 'Other team'})
        contest = self.make_contest(visibility='team')
        self.credit(self.anna, team=self.team)
        self.credit(self.tom, team=self.team)
        self.credit(self.lea, team=other_team)
        self.refresh(contest)
        self.assertEqual(self._viewers(contest, self.anna), self.anna + self.tom)
        self.assertEqual(self._viewers(contest, self.lea), self.lea)

    def test_personal_visibility_viewer_is_self_only(self):
        """Requirements: FR-SAP2-0009. Personal: each row is for its own employee only."""
        contest = self.make_contest(visibility='personal')
        self.credit(self.anna, store=self.downtown)
        self.credit(self.tom, store=self.downtown)
        self.refresh(contest)
        self.assertEqual(self._viewers(contest, self.anna), self.anna)
        self.assertEqual(self._viewers(contest, self.tom), self.tom)

    def test_company_visibility_viewers_are_all_participants(self):
        """Requirements: FR-SAP2-0009. Company-wide: every participant sees every row."""
        contest = self.make_contest(visibility='company')
        self.credit(self.anna, store=self.downtown)
        self.credit(self.lea, store=self.airport)
        self.refresh(contest)
        self.assertEqual(self._viewers(contest, self.anna), self.anna + self.lea)
        self.assertEqual(contest.participant_employee_ids, self.anna + self.lea)

    def test_leaderboard_views_carry_no_amount(self):
        """Requirements: BR-SAP2-0001. The leaderboard list and kanban show rank and measure and no
        monetary field, and the participant model has none."""
        model = self.env['incentive.contest.participant']
        self.assertFalse([n for n, f in model._fields.items() if f.type == 'monetary'])
        for view_type in ('list', 'kanban'):
            with self.subTest(view_type=view_type):
                result = model.get_view(view_type=view_type)
                self.assertIn('name="rank"', result['arch'])
                self.assertIn('name="measure_value"', result['arch'])
                for name, field in model._fields.items():
                    if field.type == 'monetary':
                        self.assertNotIn('name="%s"' % name, result['arch'])

"""Acceptance tests of EMPTY-5 (anti-gaming exclusions and the excluded sales list).

Requirements: FR-SAP2-0012, FR-SAP2-0013 (the return part; the grace part is EMPTY-7's),
FR-SAP2-0014, FR-SAP2-0015
Scenarios: SC-SAP2-0012-1, SC-SAP2-0013-1 (Return before awards), SC-SAP2-0014-1, SC-SAP2-0015-1

The refresh is ``leaderboard.refresh(contest)``; the spec names no dialog for it. A POS return is
a refund line pointing at the refunded line (``refunded_orderline_id``). A hold is an open
``incentive.hold`` of reason exceptional discount on the earning of the credit.
"""
from datetime import date

from odoo.tests import tagged

from .m2_support import M2Case


@tagged('post_install', '-at_install')
class TestExclusionsAcceptance(M2Case):

    def _entries(self, contest, reason=None):
        domain = [('contest_id', '=', contest.id)]
        if reason:
            domain.append(('excluded_reason', '=', reason))
        return self.env['incentive.contest.entry'].search(domain)

    # ----- SC-SAP2-0012-1 margin ------------------------------------------------

    def test_low_margin_line_left_out_and_listed(self):
        """Requirements: FR-SAP2-0012. Scenario "Low margin left out": minimum margin 15%, a credited line
        of 1000.00 with margin 100.00 adds nothing and is listed with reason margin and value left out
        1000.00; a line of 1000.00 with margin 200.00 counts."""
        contest = self.make_contest(measure='net_sales', min_margin_percent=15.0)
        low = self.credit(self.anna, net=1000.0, margin=100.0)
        self.credit(self.anna, net=1000.0, margin=200.0)
        stats = self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 1000.0)
        entry = self._entries(contest, 'margin')
        self.assertEqual(entry.credit_id, low)
        self.assertEqual(entry.participant_id, self.row(contest, self.anna))
        self.assertEqual(entry.value_left_out, 1000.0)
        self.assertEqual(stats.excluded, 1)

    def test_margin_exactly_at_minimum_counts(self):
        """Requirements: FR-SAP2-0012. Margin 150.00 on 1000.00 is exactly 15%: not below, so it counts;
        149.99 is below."""
        contest = self.make_contest(measure='net_sales', min_margin_percent=15.0)
        self.credit(self.anna, net=1000.0, margin=150.0)
        self.credit(self.anna, net=1000.0, margin=149.99)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 1000.0)
        self.assertEqual(len(self._entries(contest, 'margin')), 1)

    def test_line_without_net_amount_left_out_with_margin_set(self):
        """Requirements: FR-SAP2-0012. With a minimum margin set, a line with no net amount is left out too."""
        contest = self.make_contest(measure='units', min_margin_percent=15.0)
        self.credit(self.anna, quantity=1, net=0.0, margin=0.0)
        self.credit(self.anna, quantity=2, net=1000.0, margin=500.0)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 2)
        self.assertEqual(len(self._entries(contest, 'margin')), 1)

    def test_no_minimum_margin_leaves_nothing_out(self):
        """Requirements: FR-SAP2-0012. Without a minimum margin every line counts and none is listed."""
        contest = self.make_contest(measure='net_sales')
        self.credit(self.anna, net=1000.0, margin=1.0)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 1000.0)
        self.assertFalse(self._entries(contest))

    def test_refresh_twice_lists_each_excluded_sale_once(self):
        """Requirements: FR-SAP2-0012. The list is rebuilt at each refresh: two refreshes, one entry."""
        contest = self.make_contest(measure='net_sales', min_margin_percent=15.0)
        self.credit(self.anna, net=1000.0, margin=100.0)
        self.credit(self.anna, net=500.0, margin=400.0)
        self.refresh(contest)
        first = self._entries(contest)
        self.refresh(contest)
        self.assertEqual(len(self._entries(contest)), 1)
        self.assertEqual(first.credit_id, self._entries(contest).credit_id)

    # ----- SC-SAP2-0013-1 returns -----------------------------------------------

    def test_return_before_awards_removes_returned_share(self):
        """Requirements: FR-SAP2-0013. Scenario "Return before awards": Anna has 4 premium phones counted;
        2 are refunded at the till: her measure is 2."""
        contest = self.make_contest(exclude_returns=True)
        sold = self.pos_line(qty=4.0)
        self.credit(self.anna, quantity=4, pos_line=sold)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 4)
        self.pos_line(qty=-2.0, refunds=sold)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 2)

    def test_refund_ignored_when_contest_does_not_exclude_returns(self):
        """Requirements: FR-SAP2-0013. Where the contest does not exclude returns, the refund changes nothing."""
        contest = self.make_contest(exclude_returns=False)
        sold = self.pos_line(qty=4.0)
        self.credit(self.anna, quantity=4, pos_line=sold)
        self.pos_line(qty=-2.0, refunds=sold)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 4)

    def test_return_after_awards_proposed_does_not_change_ranking(self):
        """Requirements: FR-SAP2-0013. Once the contest is awarded the leaderboard is frozen: a later refund
        does not change the measure or the rank."""
        contest = self.make_contest()
        sold = self.pos_line(qty=4.0)
        self.credit(self.anna, quantity=4, pos_line=sold)
        self.credit(self.tom, quantity=3)
        self.refresh(contest)
        contest.write({'state': 'awarded'})
        self.pos_line(qty=-3.0, refunds=sold)
        self.refresh(contest)
        row = self.row(contest, self.anna)
        self.assertEqual((row.measure_value, row.rank), (4, 1))

    # ----- SC-SAP2-0014-1 duplicate customer ---------------------------------------

    def test_split_receipts_count_one_transaction_per_day(self):
        """Requirements: FR-SAP2-0014. Scenario "Split receipts": with duplicate customer control and a
        transactions measure, Anna rings three receipts for customer Lee on 2026-12-08: 1 transaction that
        day; a receipt on another day counts again; the two extra receipts are listed."""
        lee = self.env['res.partner'].create({'name': 'Lee'})
        contest = self.make_contest(measure='transactions', duplicate_customer_control=True)
        for _i in range(3):
            self.credit(self.anna, day=date(2026, 12, 8), partner=lee)
        self.credit(self.anna, day=date(2026, 12, 9), partner=lee)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 2)
        self.assertEqual(len(self._entries(contest, 'duplicate_customer')), 2)

    def test_split_receipts_count_each_without_control(self):
        """Requirements: FR-SAP2-0014. Without the control the three receipts are three transactions."""
        lee = self.env['res.partner'].create({'name': 'Lee'})
        contest = self.make_contest(measure='transactions', duplicate_customer_control=False)
        for _i in range(3):
            self.credit(self.anna, day=date(2026, 12, 8), partner=lee)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 3)
        self.assertFalse(self._entries(contest))

    def test_same_new_customer_counts_for_first_credited_participant_only(self):
        """Requirements: FR-SAP2-0014. Scenario "Same new customer": Tom is credited first with new customer
        Lee and Anna later: only Tom counts Lee; Anna's repeat is listed as a duplicate customer."""
        lee = self.env['res.partner'].create({'name': 'Lee'})
        contest = self.make_contest(measure='new_customers', duplicate_customer_control=True)
        self.credit(self.tom, day=date(2026, 12, 8), partner=lee, new_customer=True)
        later = self.credit(self.anna, day=date(2026, 12, 9), partner=lee, new_customer=True)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.tom).measure_value, 1)
        self.assertEqual(self.row(contest, self.anna).measure_value, 0)
        entry = self._entries(contest, 'duplicate_customer')
        self.assertEqual(entry.credit_id, later)
        self.assertEqual(entry.participant_id, self.row(contest, self.anna))

    # ----- SC-SAP2-0015-1 held sales ---------------------------------------------

    def _hold(self, credit, state='open'):
        plan, version = self._version()
        period = self._new('incentive.period', name='Dec 2026', date_from=date(2026, 12, 1),
                           date_to=date(2026, 12, 31), state='open')
        earning = self._new(
            'incentive.earning', earning_key='m2-earn-%d' % credit.id, event_id=credit.event_id.id,
            credit_id=credit.id, employee_id=credit.employee_id.id, plan_id=plan.id,
            version_id=version.id, currency_id=credit.currency_id.id, state='held', date=credit.date,
            period_id=period.id)
        Hold = self.env['incentive.hold']
        reasons = [k for k, _label in Hold._fields['reason'].selection if 'discount' in k]
        self.assertTrue(reasons, 'the main app has no exceptional discount hold reason')
        return Hold.sudo().create({'earning_id': earning.id, 'reason': reasons[0], 'state': state})

    def test_held_line_left_out_as_under_review_until_cleared(self):
        """Requirements: FR-SAP2-0015. Scenario "Held then cleared": Anna's line has an open hold for an
        exceptional discount: it adds nothing and is listed 'under review'; once the supervisor clears the
        hold and the leaderboard refreshes, the line counts and the entry is gone."""
        contest = self.make_contest()
        held = self.credit(self.anna, quantity=5)
        self.credit(self.anna, quantity=2)
        hold = self._hold(held)
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 2)
        entry = self._entries(contest, 'under_review')
        self.assertEqual(entry.credit_id, held)
        hold.write({'state': 'cleared', 'resolved_by_id': self.u_sam.id,
                    'resolved_at': '2026-12-09 10:00:00', 'resolution_note': 'Checked at the till'})
        self.refresh(contest)
        self.assertEqual(self.row(contest, self.anna).measure_value, 7)
        self.assertFalse(self._entries(contest, 'under_review'))

    # ----- the excluded sales list ------------------------------------------------

    def test_excluded_sales_list_view_shows_reason_and_value(self):
        """Requirements: FR-SAP2-0012. The module gives the excluded sales a list with the sale, its reason
        and the value left out, in Odoo 20 syntax."""
        arch = self.env['incentive.contest.entry'].get_view(view_type='list')['arch']
        for name in ('participant_id', 'excluded_reason', 'value_left_out', 'date'):
            self.assertIn('name="%s"' % name, arch)
        self.assertNotIn('attrs=', arch)

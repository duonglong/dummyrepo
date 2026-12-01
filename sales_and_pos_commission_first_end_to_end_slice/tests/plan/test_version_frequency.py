"""Frequencies of a plan version and the settlement frequency read for a period.

Requirements: FR-SAP-068
"""
from datetime import date

from odoo.tests import tagged

from ..test_plan_acceptance import PlanCommon
from ...services.base.exceptions import IncentiveRefusal
from ...services.plan.frequency import settlement_frequency_for


@tagged('post_install', '-at_install')
class TestVersionFrequency(PlanCommon):
    """Requirements: FR-SAP-068."""

    def _versions(self, quarterly_start=date(2026, 7, 1)):
        v1 = self._approved(self._version(date_start=date(2026, 1, 1)))
        v2 = self._version(number=2, date_start=quarterly_start)
        v2.with_user(self.u_bob).write({'settlement_frequency': 'quarterly'})
        self._approved(v2)
        return v1, v2

    def test_defaults_are_daily_and_monthly(self):
        version = self._version()
        self.assertEqual((version.calculation_frequency, version.settlement_frequency), ('daily', 'monthly'))

    def test_copy_keeps_frequencies_and_leaves_the_source(self):
        v1 = self._approved(self._version())
        v2 = v1.with_user(self.u_bob).copy()
        v2.with_user(self.u_bob).write({'settlement_frequency': 'quarterly'})
        self.assertEqual((v1.settlement_frequency, v2.calculation_frequency), ('monthly', 'daily'))

    def test_frequency_frozen_from_approved(self):
        version = self._approved(self._version())
        with self.assertRaises(IncentiveRefusal):
            version.with_user(self.u_bob).write({'calculation_frequency': 'weekly'})
        self.assertEqual(version.calculation_frequency, 'daily')

    def test_period_reads_the_version_in_force(self):
        _v1, _v2 = self._versions()
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 8, 15)), 'quarterly')
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 5, 1)), 'monthly')

    def test_quarterly_version_starting_mid_quarter_does_not_apply_to_that_quarter(self):
        self._versions(quarterly_start=date(2026, 8, 1))
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 8, 20)), 'monthly')
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 11, 3)), 'quarterly')

    def test_fiscal_quarters_follow_the_company_year_end(self):
        self.plan.company_id.sudo().write({'fiscalyear_last_month': '11', 'fiscalyear_last_day': 30})  # fiscal year December to November: quarters start in Dec, Mar, Jun, Sep
        self._versions(quarterly_start=date(2026, 12, 1))
        self.assertEqual(settlement_frequency_for(self.plan, date(2027, 1, 15)), 'quarterly')  # a calendar quarter would start on 1 January
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 11, 10)), 'monthly')

    def test_quarter_is_not_split_when_a_later_version_returns_to_monthly(self):
        v1 = self._version(date_start=date(2026, 1, 1))
        v1.with_user(self.u_bob).write({'settlement_frequency': 'quarterly'})
        self._approved(v1)
        self._approved(self._version(number=2, date_start=date(2026, 2, 1)))
        for month in (1, 2, 3):
            self.assertEqual(settlement_frequency_for(self.plan, date(2026, month, 10)), 'quarterly')
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 4, 10)), 'monthly')

    def test_archived_draft_does_not_decide_the_frequency(self):
        v1 = self._approved(self._version(date_start=date(2026, 1, 1)))
        draft = self._version(number=2, date_start=date(2026, 3, 1))
        draft.with_user(self.u_bob).write({'settlement_frequency': 'quarterly'})
        draft.with_user(self.u_bob).action_archive_version()
        self.assertEqual(draft.state, 'archived')
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 4, 10)), 'monthly')
        self.assertEqual(v1.settlement_frequency, 'monthly')

    def test_plan_without_approved_version_settles_monthly(self):
        self.assertEqual(settlement_frequency_for(self.plan, date(2026, 8, 1)), 'monthly')

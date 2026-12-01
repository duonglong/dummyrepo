"""Overlap, proration and access of target assignments.

Requirements: FR-SAP-0005, FR-SAP-0006
"""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..test_targets_acceptance import TargetCommon


@tagged('post_install', '-at_install')
class TestAssignmentOverlap(TargetCommon):
    """Requirements: FR-SAP-0005, FR-SAP-0006."""

    def _full(self, employee, name='T', value=3100.0):
        target = self._employee_target(employee, name, date(2026, 12, 1), date(2026, 12, 31), value=value)
        return target, self._assign(target, employee, date(2026, 12, 1), date(2026, 12, 31))

    def test_ended_assignment_does_not_overlap(self):
        _target, first = self._full(self.anna, 'First')
        first.write({'state': 'ended'})
        second = self._employee_target(self.anna, 'Second', date(2026, 12, 1), date(2026, 12, 31))
        self.assertTrue(self._assign(second, self.anna, date(2026, 12, 10), date(2026, 12, 31)).exists())

    def test_reactivating_an_ended_assignment_runs_the_check(self):
        _target, first = self._full(self.anna, 'First')
        first.write({'state': 'ended'})
        second = self._employee_target(self.anna, 'Second', date(2026, 12, 1), date(2026, 12, 31))
        self._assign(second, self.anna, date(2026, 12, 10), date(2026, 12, 31))
        with self.assertRaises(ValidationError):
            first.write({'state': 'active'})

    def test_changing_dates_into_an_overlap_is_refused(self):
        self._full(self.anna, 'First')
        second = self._employee_target(self.anna, 'Second', date(2027, 1, 1), date(2027, 1, 31))
        later = self._assign(second, self.anna, date(2027, 1, 1), date(2027, 1, 31))
        with self.assertRaises(ValidationError):
            later.write({'date_from': date(2026, 12, 20)})

    def test_totals_up_to_one_hundred_are_accepted_in_steps(self):
        _target, first = self._full(self.anna, 'First')
        first.allocation_percent = 40.0
        other = self._employee_target(self.anna, 'Second', date(2026, 12, 1), date(2026, 12, 31))
        self.assertTrue(self._assign(other, self.anna, date(2026, 12, 1), date(2026, 12, 31), 60.0).exists())
        third = self._employee_target(self.anna, 'Third', date(2026, 12, 1), date(2026, 12, 31))
        with self.assertRaises(ValidationError):
            self._assign(third, self.anna, date(2026, 12, 1), date(2026, 12, 31), 10.0)

    def test_team_assignee_needs_a_team(self):
        target = self._employee_target(self.anna, 'T', date(2026, 12, 1), date(2026, 12, 31))
        with self.assertRaises(ValidationError):
            self.env['incentive.target.assignment'].create({'target_id': target.id, 'assignee_type': 'team'})

    def test_dates_default_to_the_target_period(self):
        target = self._employee_target(self.anna, 'T', date(2026, 12, 1), date(2026, 12, 31))
        assignment = self.env['incentive.target.assignment'].create({
            'target_id': target.id, 'assignee_type': 'employee', 'employee_id': self.anna.id})
        self.assertEqual((assignment.date_from, assignment.date_to), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual(assignment.prorated_value, 3100.0)

    def test_proration_follows_the_dates_after_a_change(self):
        _target, assignment = self._full(self.ben)
        assignment.write({'date_from': date(2026, 12, 17)})
        self.assertEqual(assignment.prorated_value, 1500.0)

    def test_the_assignee_reads_only_their_own_assignment(self):
        _t, own = self._full(self.anna, 'Anna')
        _t, other = self._full(self.ben, 'Ben')
        seen = self.env['incentive.target.assignment'].with_user(self.cashier_user).search([])
        self.assertEqual(seen, own)
        self.assertIn(other, self.env['incentive.target.assignment'].with_user(self.adm).search([]))

    def test_changing_the_measure_of_a_target_checks_the_overlap(self):
        """Requirements: FR-SAP-0005."""
        _target, _first = self._full(self.anna, 'First')
        second = self._employee_target(self.anna, 'Second', date(2026, 12, 1), date(2026, 12, 31), measure='quantity')
        self._assign(second, self.anna, date(2026, 12, 1), date(2026, 12, 31))
        with self.assertRaises(ValidationError):
            second.write({'measure': 'amount'})

    def test_a_plan_without_proration_gives_the_whole_target(self):
        """Requirements: FR-SAP-0006."""
        plan = self.env['incentive.plan'].create({'name': 'No proration plan', 'company_id': self.company.id})
        self.env['incentive.plan.version'].create({
            'plan_id': plan.id, 'number': 1, 'date_start': date(2026, 1, 1), 'milestone': 'inv_posted',
            'basis': 'invoiced', 'recovery_method': 'carry_forward'})
        target = self._employee_target(self.anna, 'Planned', date(2026, 12, 1), date(2026, 12, 31), plan_id=plan.id)
        assignment = self._assign(target, self.anna, date(2026, 12, 17), date(2026, 12, 31))
        self.assertEqual(assignment.prorated_value, 3100.0)
        plan.version_ids.write({'proration': True})
        self.assertEqual(assignment.prorated_value, 1500.0)

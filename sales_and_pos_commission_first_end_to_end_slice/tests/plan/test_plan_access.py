"""Access to plans, versions and rules by role and company.

Requirements: FR-SAP-0063, FR-SAP-0067, FR-SAP-0065
"""
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from ..test_plan_acceptance import M, PlanCommon


@tagged('post_install', '-at_install')
class TestPlanAccess(PlanCommon):
    """Requirements: FR-SAP-0063, FR-SAP-0067."""

    def test_managers_and_supervisors_read_plans_in_their_company(self):
        version = self._version()
        for group in ('sales_manager', 'supervisor'):
            user = self._user('pl_' + group, group)
            self.assertEqual(version.with_user(user).state, 'draft', group)
            self.assertEqual(version.rule_ids.with_user(user).name, 'Flat', group)
            with self.assertRaises(AccessError, msg=group):
                version.with_user(user).write({'milestone': 'so_confirmed'})

    def test_reviewer_reads_but_cannot_edit_terms(self):
        version = self._version()
        with self.assertRaises(AccessError):
            version.with_user(self.u_carla).write({'milestone': 'so_confirmed'})
        with self.assertRaises(AccessError):
            version.rule_ids.with_user(self.u_carla).write({'rate_percent': 9})

    def test_reviewer_cannot_submit_or_schedule(self):
        version = self._version()
        with self.assertRaises(AccessError):
            version.with_user(self.u_carla).action_submit_testing()

    def test_system_administrator_alone_cannot_read_plans(self):
        with self.assertRaises(AccessError):
            self._version().with_user(self.u_sys).read(['state'])

    def test_user_of_another_company_does_not_see_the_plan(self):
        other = self.env['res.company'].create({'name': 'Other Access Co'})
        outsider = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'pl_out', 'login': 'pl_out', 'email': 'pl_out@example.com',
            'company_id': other.id, 'company_ids': [Command.set([other.id])],
            'group_ids': [Command.set([self.env.ref('base.group_user').id,
                                       self.env.ref('%s.group_incentive_admin' % M).id])]})
        version = self._version()
        self.assertFalse(self.env['incentive.plan.version'].with_user(outsider).search([('id', '=', version.id)]))
        with self.assertRaises(AccessError):
            version.with_user(outsider).read(['state'])
        self.assertFalse(self.env['incentive.rule'].with_user(outsider).search([('id', '=', version.rule_ids.id)]))

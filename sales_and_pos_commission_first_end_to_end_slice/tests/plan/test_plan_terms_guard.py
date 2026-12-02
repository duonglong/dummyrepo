"""Who changed the terms of a version, and the refusal to let them approve it.

Requirements: FR-SAP-0011
"""
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..test_plan_acceptance import PlanCommon, code_of


@tagged('post_install', '-at_install')
class TestPlanTermsGuard(PlanCommon):
    """Requirements: FR-SAP-0011."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.u_adm3 = cls._user('pl_adm3', 'admin')

    def test_pool_member_change_records_the_editor_on_open_versions(self):
        version = self._version()
        employee = self.env['hr.employee'].create({'name': 'Pool Pat', 'company_id': self.company.id})
        member = self.env['incentive.pool.member'].with_user(self.u_adm2).create({
            'plan_id': self.plan.id, 'employee_id': employee.id})
        self.assertIn(self.u_adm2, version.terms_editor_ids)
        member.with_user(self.u_bob).unlink()
        self.assertIn(self.u_bob, version.terms_editor_ids)

    def test_pool_member_change_does_not_touch_an_approved_version(self):
        version = self._approved(self._version())
        employee = self.env['hr.employee'].create({'name': 'Pool Pat', 'company_id': self.company.id})
        self.env['incentive.pool.member'].with_user(self.u_adm2).create({
            'plan_id': self.plan.id, 'employee_id': employee.id})
        self.assertNotIn(self.u_adm2, version.terms_editor_ids)

    def test_editor_list_cannot_be_written_by_hand(self):
        version = self._version()
        with self.assertRaises(UserError):
            version.with_user(self.u_bob).write({'terms_editor_ids': [Command.clear()]})
        self.assertIn(self.u_bob, version.terms_editor_ids)

    def test_editors_are_not_copied(self):
        version = self._version()
        version.rule_ids.with_user(self.u_adm2).write({'rate_percent': 3.0})
        copy = version.with_user(self.u_adm3).copy()
        self.assertEqual(copy.terms_editor_ids, self.u_adm3)

    def test_editor_is_refused_with_self_approval(self):
        version = self._version()
        version.rule_ids.with_user(self.u_adm2).write({'rate_percent': 3.0})
        version.with_user(self.u_bob).action_submit_testing()
        with self.assertRaises(UserError) as caught:
            version.with_user(self.u_adm2).action_approve()
        self.assertEqual(code_of(caught.exception), 'self_approval')

    def test_creating_a_version_with_a_named_author_records_the_creator_as_editor(self):
        """Q1: author_id is a value the caller names; the acting user still cannot approve."""
        version = self.env['incentive.plan.version'].with_user(self.u_adm3).create({
            'plan_id': self.plan.id, 'date_start': '2026-01-01', 'author_id': self.u_bob.id,
            'number': 2, 'milestone': 'inv_posted', 'basis': 'invoiced', 'recovery_method': 'carry_forward'})
        self.assertEqual(version.terms_editor_ids, self.u_adm3 | self.u_bob)
        version.with_user(self.u_bob).action_submit_testing()
        with self.assertRaises(UserError) as caught:
            version.with_user(self.u_adm3).action_approve()
        self.assertEqual(code_of(caught.exception), 'self_approval')

    def test_the_form_hides_approve_from_an_editor_only(self):
        """Requirements: FR-SAP-0011. Flag behind the hidden Approve button (the button itself is a screen check)."""
        version = self._version()
        version.rule_ids.with_user(self.u_adm2).write({'rate_percent': 3.0})
        self.assertTrue(version.with_user(self.u_adm2).is_terms_editor)
        self.assertTrue(version.with_user(self.u_bob).is_terms_editor)
        self.assertFalse(version.with_user(self.u_carla).is_terms_editor)

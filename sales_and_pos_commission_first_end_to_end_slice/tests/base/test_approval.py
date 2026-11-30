from types import SimpleNamespace

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import approval, scope

from ..common import IncentiveCommon


@tagged('post_install', '-at_install')
class TestApproval(IncentiveCommon):
    """Requirements: FR-SAP-0065, BR-SAP-0004. Separation of duties and the manager lookup."""

    def _item(self, author, employee=None, company=None):
        return SimpleNamespace(
            env=self.env, create_uid=author, company_id=company or self.company_a,
            employee_id=employee or self.env['hr.employee'], _fields={})

    def _code(self, item, user, kind):
        with self.assertRaises(UserError) as caught:
            approval.check_can_approve(item, user, kind)
        return caught.exception.code

    def test_author_cannot_approve(self):
        self.assertEqual(self._code(self._item(self.users['admin']), self.users['admin'], 'plan_version'), 'self_approval')

    def test_other_reviewer_and_admin_approve_a_version(self):
        item = self._item(self.users['admin'])
        approval.check_can_approve(item, self.users['reviewer'], 'plan_version')

    def test_manager_approves_statement_of_their_employee_only(self):
        item = self._item(self.users['admin'], self.emp_staff)
        approval.check_can_approve(item, self.users['sales_manager'], 'statement')
        stranger = self._create_user('inc_stranger', ['sales_manager'])
        self.assertEqual(self._code(item, stranger, 'statement'), 'no_right')

    def test_employee_cannot_approve_item_that_pays_them(self):
        item = self._item(self.users['admin'], self.emp_manager)
        self.assertEqual(self._code(item, self.users['sales_manager'], 'statement'), 'self_approval')

    def test_system_administrator_alone_has_no_right(self):
        system_only = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'inc_sys', 'login': 'inc_sys', 'email': 'inc_sys@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id, self.env.ref('base.group_system').id])],
        })
        for kind in ('plan_version', 'statement', 'write_off'):
            item = self._item(self.users['admin'], self.emp_staff)
            self.assertEqual(self._code(item, system_only, kind), 'no_right', kind)

    def test_write_off_is_finance_only(self):
        item = self._item(self.users['admin'], self.emp_staff)
        self.assertEqual(self._code(item, self.users['sales_manager'], 'write_off'), 'no_right')
        approval.check_can_approve(item, self.users['reviewer'], 'write_off')

    def test_record_of_another_company_is_refused(self):
        item = self._item(self.users['admin'], company=self.company_b)
        self.assertEqual(self._code(item, self.users['reviewer'], 'plan_version'), 'no_right')

    def test_manager_lookup_uses_parent_then_team_leader(self):
        self.assertEqual(scope.manager_users(self.emp_staff), self.users['sales_manager'])
        self.assertTrue(scope.is_manager_of(self.users['sales_manager'], self.emp_staff))
        self.assertFalse(scope.is_manager_of(self.users['admin'], self.emp_staff))
        self.assertFalse(scope.manager_users(self.emp_manager))

from odoo import Command
from odoo.tests.common import TransactionCase

M = 'sales_and_pos_commission_first_end_to_end_slice'
GROUPS = ('cashier', 'sales_rep', 'supervisor', 'sales_manager', 'admin', 'reviewer', 'executive', 'detail_viewer')


class IncentiveCommon(TransactionCase):
    """Two companies, one user per incentive group, employees with parent links and a portal user."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': 'Incentive Company B'})
        cls.emp_manager = cls.env['hr.employee'].create({'name': 'Incentive Manager'})
        cls.emp_staff = cls.env['hr.employee'].create({'name': 'Incentive Staff', 'parent_id': cls.emp_manager.id})
        cls.users = {}
        for group in GROUPS:
            cls.users[group] = cls._create_user('inc_%s' % group, [group])
        cls.users['sales_manager'].incentive_employee_id = cls.emp_manager
        cls.emp_manager.user_id = cls.users['sales_manager']
        cls.users['cashier'].incentive_employee_id = cls.emp_staff
        cls.emp_staff.user_id = cls.users['cashier']
        cls.portal_user = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Incentive Portal', 'login': 'inc_portal', 'email': 'inc_portal@example.com',
            'group_ids': [Command.set([cls.env.ref('base.group_portal').id])],
        })

    @classmethod
    def _create_user(cls, login, groups):
        group_ids = [cls.env.ref('base.group_user').id] + [
            cls.env.ref('%s.group_incentive_%s' % (M, name)).id for name in groups]
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'group_ids': [Command.set(group_ids)],
        })

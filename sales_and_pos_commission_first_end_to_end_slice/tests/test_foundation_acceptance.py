"""Acceptance tests of EMPTY-24 (groups, menus, audit trail, approval and scope services).

Requirements: FR-SAP-0063, FR-SAP-0065, FR-SAP-0066, BR-SAP-0004

The service functions are reached through the registry/importlib at run time so a
missing module fails the test, not the import. The approval service is given a
stand-in record (create_uid, employee_id, company_id) because the plan, statement
and adjustment models are built by later tasks; the form/menu steps are left to the
build. Names the design leaves open (decided here): approval kinds 'plan_version'
and 'statement'; refusal codes 'self_approval' / 'paid_employee' for own items and
'no_right' / 'not_approver' for a missing group.
"""
import importlib

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

M = 'sales_and_pos_commission_first_end_to_end_slice'
GROUPS = ['cashier', 'sales_rep', 'supervisor', 'sales_manager', 'admin',
          'reviewer', 'executive', 'detail_viewer']


def svc(path):
    return importlib.import_module('odoo.addons.%s.%s' % (M, path))


class FoundationCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Emp = cls.env['hr.employee']
        cls.emp_eva = Emp.create({'name': 'Eva Manager'})
        cls.emp_ben = Emp.create({'name': 'Ben', 'parent_id': cls.emp_eva.id})
        cls.u_eva = cls._user('fnd_eva', ['sales_manager'], cls.emp_eva)
        cls.u_ben = cls._user('fnd_ben', ['cashier'], cls.emp_ben)
        cls.u_bob = cls._user('fnd_bob', ['admin'])
        cls.u_carla = cls._user('fnd_carla', ['reviewer'])
        cls.u_adm2 = cls._user('fnd_adm2', ['admin'])
        cls.u_cash = cls._user('fnd_cash', ['cashier'])
        cls.u_sys = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'fnd_sys', 'login': 'fnd_sys', 'email': 'fnd_sys@example.com',
            'group_ids': [Command.set([cls.env.ref('base.group_user').id,
                                       cls.env.ref('base.group_system').id])],
        })

    @classmethod
    def _user(cls, login, groups, employee=None):
        env = cls.env
        gids = [env.ref('base.group_user').id] + [
            env.ref('%s.group_incentive_%s' % (M, g)).id for g in groups]
        vals = {'name': login, 'login': login, 'email': login + '@example.com',
                'group_ids': [Command.set(gids)]}
        if employee:
            vals['incentive_employee_id'] = employee.id
        user = env['res.users'].with_context(no_reset_password=True).create(vals)
        if employee:
            employee.user_id = user
        return user


@tagged('post_install', '-at_install')
class TestGroupsAndMenusAcceptance(FoundationCommon):
    """Requirements: FR-SAP-0063. The eight role groups, root menu and sections exist."""

    def test_module_installed_with_root_menu_and_sections(self):
        root = self.env.ref('%s.menu_incentive_root' % M)
        self.assertEqual(root.name, 'Incentives')
        for xmlid in ('my', 'operations', 'close', 'config'):
            menu = self.env.ref('%s.menu_incentive_%s' % (M, xmlid))
            self.assertEqual(menu.parent_id, root, xmlid)
            self.assertTrue(menu.group_ids, 'menu_incentive_%s carries groups' % xmlid)

    def test_eight_groups_under_privilege_incentives(self):
        privilege = self.env.ref('%s.privilege_incentives' % M)
        for g in GROUPS:
            group = self.env.ref('%s.group_incentive_%s' % (M, g))
            self.assertEqual(group.privilege_id, privilege, g)

    def test_system_admin_and_internal_user_imply_no_incentive_group(self):
        incentive = self.env['res.groups']
        for g in GROUPS:
            incentive |= self.env.ref('%s.group_incentive_%s' % (M, g))
        for base in ('base.group_system', 'base.group_user'):
            implied = self.env.ref(base).all_implied_ids
            self.assertFalse(implied & incentive, base)

    def test_user_carries_employee_link_and_assigned_stores(self):
        config = self.env['pos.config'].create({'name': 'Fnd Till'})
        self.u_eva.incentive_pos_config_ids = [Command.set(config.ids)]
        self.assertEqual(self.u_eva.incentive_employee_id, self.emp_eva)
        self.assertEqual(self.u_eva.incentive_pos_config_ids, config)

    def test_fixed_catalogs_shipped_as_data(self):
        codes = set(self.env['incentive.reason.code'].search([]).mapped('code'))
        for code in ('MANUAL_RECOGNITION', 'PLAN_CORRECTION', 'ATTRIBUTION_CHANGE',
                     'DATA_CORRECTION', 'RETURN_REVERSAL', 'PAYMENT_REVERSAL'):
            self.assertIn(code, codes)
        self.assertEqual(self.env['incentive.attribution.role'].search_count([]), 7)


@tagged('post_install', '-at_install')
class TestAuditTrailAcceptance(FoundationCommon):
    """Requirements: FR-SAP-0066 (protected audit trail)."""

    def _event(self):
        event = svc('services.base.audit').log(
            self.env, 'plan_version_approved', self.emp_ben, old='testing', new='approved')
        self.env.flush_all()
        return event

    def test_log_creates_one_event_with_values(self):
        before = self.env['incentive.audit.event'].search_count([])
        event = self._event()
        self.assertEqual(self.env['incentive.audit.event'].search_count([]), before + 1)
        self.assertEqual(event.action, 'plan_version_approved')
        self.assertEqual(event.res_model, 'hr.employee')
        self.assertEqual(event.res_id, self.emp_ben.id)
        self.assertEqual(event.user_id, self.env.user)
        self.assertTrue(event.event_at)
        self.assertTrue(event.company_id)
        self.assertIn('testing', str(event.old_values))
        self.assertIn('approved', str(event.new_values))

    def test_write_refused_even_for_superuser(self):
        event = self._event()
        with self.assertRaises(UserError) as cm:
            event.write({'note': 'edited'})
        self.assertIn(getattr(cm.exception, 'code', None), ('audit_immutable', 'immutable'))

    def test_unlink_refused_for_admin_group_user(self):
        event = self._event()
        with self.assertRaises(UserError) as cm:
            event.with_user(self.u_bob).unlink()
        self.assertIn(getattr(cm.exception, 'code', None), ('audit_immutable', 'immutable', None))
        with self.assertRaises(UserError):
            event.unlink()
        self.assertTrue(event.exists())

    def test_admin_group_nobody_can_write(self):
        event = self._event()
        with self.assertRaises(UserError):
            event.with_user(self.u_bob).write({'note': 'x'})

    def test_cashier_cannot_read_event_admin_and_reviewer_can(self):
        event = self._event()
        with self.assertRaises(AccessError):
            event.with_user(self.u_cash).read(['action'])
        self.assertEqual(event.with_user(self.u_bob).read(['action'])[0]['action'],
                         'plan_version_approved')
        self.assertEqual(event.with_user(self.u_carla).read(['action'])[0]['action'],
                         'plan_version_approved')


class _Item:
    """Stand-in for an approvable record (version, statement, adjustment)."""

    def __init__(self, env, create_uid, employee=None):
        self.env = env
        self.id = 0
        self.ids = []
        self._name = 'incentive.statement'
        self.create_uid = create_uid
        self.employee_id = employee if employee is not None else env['hr.employee']
        self.company_id = env.company


@tagged('post_install', '-at_install')
class TestApprovalServiceAcceptance(FoundationCommon):
    """Requirements: FR-SAP-0065, BR-SAP-0004 (service-level separation of duties)."""

    def _check(self, item, user, kind):
        return svc('services.base.approval').check_can_approve(item, user, kind)

    def test_author_cannot_approve_own_version(self):
        item = _Item(self.env, self.u_bob)
        with self.assertRaises(UserError) as cm:
            self._check(item, self.u_bob, 'plan_version')
        self.assertEqual(getattr(cm.exception, 'code', None), 'self_approval')

    def test_reviewer_and_other_admin_may_approve_version(self):
        item = _Item(self.env, self.u_bob)
        self.assertFalse(self._check(item, self.u_carla, 'plan_version'))
        self.assertFalse(self._check(item, self.u_adm2, 'plan_version'))

    def test_manager_may_approve_report_statement(self):
        item = _Item(self.env, self.u_adm2, employee=self.emp_ben)
        self.assertFalse(self._check(item, self.u_eva, 'statement'))

    def test_employee_cannot_approve_item_that_pays_them(self):
        item = _Item(self.env, self.u_adm2, employee=self.emp_eva)
        with self.assertRaises(UserError) as cm:
            self._check(item, self.u_eva, 'statement')
        self.assertIn(getattr(cm.exception, 'code', None), ('self_approval', 'paid_employee'))

    def test_system_administrator_alone_has_no_approval_right(self):
        for kind, employee in (('plan_version', None), ('statement', self.emp_ben)):
            item = _Item(self.env, self.u_adm2, employee=employee)
            with self.assertRaises(UserError) as cm:
                self._check(item, self.u_sys, kind)
            self.assertIn(getattr(cm.exception, 'code', None), ('no_right', 'not_approver'), kind)

    def test_cashier_group_cannot_approve_version(self):
        item = _Item(self.env, self.u_bob)
        with self.assertRaises(UserError) as cm:
            self._check(item, self.u_cash, 'plan_version')
        self.assertIn(getattr(cm.exception, 'code', None), ('no_right', 'not_approver'))


@tagged('post_install', '-at_install')
class TestScopeServiceAcceptance(FoundationCommon):
    """Requirements: FR-SAP-0065 (manager of an employee: direct manager's user, else team leader)."""

    def test_manager_is_direct_managers_user(self):
        scope = svc('services.base.scope')
        self.assertEqual(scope.manager_users(self.emp_ben), self.u_eva)
        self.assertTrue(scope.is_manager_of(self.u_eva, self.emp_ben))
        self.assertFalse(scope.is_manager_of(self.u_bob, self.emp_ben))
        self.assertFalse(scope.is_manager_of(self.u_ben, self.emp_ben))

    def test_manager_falls_back_to_sales_team_leader(self):
        scope = svc('services.base.scope')
        emp_tom = self.env['hr.employee'].create({'name': 'Tom NoParent'})
        u_tom = self._user('fnd_tom', ['sales_rep'], emp_tom)
        u_lea = self._user('fnd_lea', ['sales_manager'])
        team = self.env['crm.team'].create({'name': 'Fnd Team', 'user_id': u_lea.id})
        self.env['crm.team.member'].create({'crm_team_id': team.id, 'user_id': u_tom.id})
        self.assertEqual(scope.manager_users(emp_tom), u_lea)
        self.assertTrue(scope.is_manager_of(u_lea, emp_tom))

    def test_no_manager_gives_empty_set(self):
        scope = svc('services.base.scope')
        lone = self.env['hr.employee'].create({'name': 'Lone'})
        self.assertFalse(scope.manager_users(lone))

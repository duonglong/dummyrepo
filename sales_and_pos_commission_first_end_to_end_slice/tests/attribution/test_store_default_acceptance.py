"""Acceptance tests of EMPTY-53: default employee on the POS store and the store default credit step.

Requirements: FR-SAP-071, FR-SAP-072
Scenarios: SC-SAP-071-01, SC-SAP-072-01

Names decided here: ``pos.config.incentive_default_employee_id`` (design); the audit event
``store_default_changed`` is written on the store and carries the old and new employee names in its
old/new values; a refusal of another company's employee is a ValidationError or UserError whose text says
``company``; a user who is not an incentive administrator gets an AccessError; the credit role of the step is
``role_store_team`` and its origin ``store_default``.
Left to the build: the store settings form (UX-SAP-009) and the attribution gap list (EMPTY-33), which only reads
orders that capture leaves without credit. Ida and Ben hold the native POS manager right, so only the incentive
rule decides.
"""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..common_m2 import M
from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestStoreDefaultAcceptance(AttributionCommon):
    """Requirements: FR-SAP-071, FR-SAP-072. Scenarios: SC-SAP-071-01, SC-SAP-072-01."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        extra = [cls.env.ref('point_of_sale.group_pos_manager').id, cls.env.ref('hr.group_hr_user').id]
        cls.ida = cls._user('inc_ida53', 'admin')
        cls.ida.write({'group_ids': [Command.link(group) for group in extra]})
        cls.ben_user = cls._user('inc_ben53', 'sales_rep')
        cls.ben_user.write({'group_ids': [Command.link(group) for group in extra]})
        cls.paul = cls._employee('Paul Default')
        cls.dana = cls._employee('Dana Default')
        company_b = cls.env['res.company'].create({'name': 'Store Default Company B'})
        cls.zoe = cls.env['hr.employee'].create({'name': 'Zoe Elsewhere', 'company_id': company_b.id})

    def _set_default(self, employee, user=None):
        self.config.with_user(user or self.ida).write({'incentive_default_employee_id': employee.id})

    def _no_cashier_order(self):
        return self._paid_pos_order_no_employee()

    def _store_version(self):
        return self._pos_version('explicit', 'cashier', 'store_default')

    def _store_events(self):
        self.env.flush_all()
        return self.env['incentive.audit.event'].search([
            ('action', '=', 'store_default_changed'), ('res_model', '=', 'pos.config'),
            ('res_id', '=', self.config.id)], order='id')

    # ---- SC-SAP-071-01 -------------------------------------------------------------------
    def test_administrator_sets_the_store_default_and_it_is_audited(self):
        self._set_default(self.paul)
        self.assertEqual(self.config.incentive_default_employee_id, self.paul)
        events = self._store_events()
        self.assertEqual(len(events), 1)
        self.assertNotIn('Paul', str(events.old_values))
        self.assertIn('Paul', str(events.new_values))

    def test_a_change_audits_the_old_and_the_new_employee(self):
        self._set_default(self.paul)
        self._set_default(self.dana)
        events = self._store_events()
        self.assertEqual(len(events), 2)
        self.assertIn('Paul', str(events[-1].old_values))
        self.assertIn('Dana', str(events[-1].new_values))

    def test_an_employee_of_another_company_is_refused_naming_the_company(self):
        with self.assertRaises(UserError) as caught:
            self._set_default(self.zoe)
        self.assertIn('company', str(caught.exception).lower())
        self.assertFalse(self.config.incentive_default_employee_id)

    def test_an_archived_employee_is_refused(self):
        self.paul.active = False
        with self.assertRaises(UserError):
            self._set_default(self.paul)

    def test_a_sales_representative_cannot_change_it(self):
        with self.assertRaises(AccessError):
            self._set_default(self.paul, user=self.ben_user)
        self.assertFalse(self.config.incentive_default_employee_id)

    def test_changing_the_default_does_not_move_captured_credit(self):
        self._set_default(self.paul)
        order = self._no_cashier_order()
        version = self._store_version()
        self._capture(order, version)
        self._set_default(self.dana)
        stored = self.env['incentive.attribution'].search([
            ('source_model', '=', 'pos.order'), ('source_id', '=', order.id), ('state', '=', 'captured')])
        self.assertEqual(stored.employee_id, self.paul)
        self.assertEqual(self._capture(order, version).employee_id, self.paul)

    # ---- SC-SAP-072-01 -------------------------------------------------------------------
    def test_fallback_to_the_store_default_gives_full_credit_in_the_store_role(self):
        self._set_default(self.paul)
        credited = self._capture(self._no_cashier_order(), self._store_version())
        self.assertEqual(len(credited), 1)
        self.assertEqual((credited.employee_id, credited.share_percent), (self.paul, 100.0))
        self.assertEqual(credited.origin, 'store_default')
        self.assertEqual(credited.role_id, self.env.ref('%s.role_store_team' % M))

    def test_a_store_without_a_default_credits_nobody(self):
        self._set_default(self.paul)
        self._set_default(self.env['hr.employee'])
        self.assertFalse(self.config.incentive_default_employee_id)
        self.assertFalse(self._capture(self._no_cashier_order(), self._store_version()))

    def test_an_archived_default_employee_credits_nobody(self):
        self._set_default(self.paul)
        self.paul.active = False
        self.assertFalse(self._capture(self._no_cashier_order(), self._store_version()))

    def test_the_cashier_comes_before_the_store_default(self):
        self._set_default(self.paul)
        order = self._pos_order(self.anna, [(self._product('Cashier first item', 50.0), 1, 0.0)])
        credited = self._capture(order, self._store_version())
        self.assertEqual({(a.employee_id, a.origin, a.share_percent) for a in credited},
                         {(self.anna, 'cashier', 100.0)})

    def test_the_step_credits_nobody_for_a_sales_order(self):
        """Requirements: FR-SAP-072. A sales order has no store."""
        self._set_default(self.paul)
        version = self._sales_version('store_default')
        self.assertFalse(self._capture(self._order(), version))

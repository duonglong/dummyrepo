from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit

from ..common import IncentiveCommon


@tagged('post_install', '-at_install')
class TestAudit(IncentiveCommon):
    """Requirements: FR-SAP-0066. The audit trail is written by the service only and never edited."""

    def _event(self):
        return audit.log(self.env, 'plan_version_approved', self.emp_staff, old='testing', new='approved')

    def test_log_creates_one_event_with_old_and_new_state(self):
        before = self.env['incentive.audit.event'].search_count([])
        event = self._event()
        self.assertEqual(self.env['incentive.audit.event'].search_count([]), before + 1)
        self.assertEqual((event.old_values, event.new_values), ('testing', 'approved'))
        self.assertEqual((event.user_id, event.res_model, event.res_id), (self.env.user, 'hr.employee', self.emp_staff.id))
        self.assertTrue(event.event_at)

    def test_direct_create_is_refused(self):
        with self.assertRaises(UserError) as caught:
            self.env['incentive.audit.event'].create({
                'company_id': self.env.company.id, 'user_id': self.env.user.id,
                'action': 'plan_changed', 'res_model': 'hr.employee', 'res_id': self.emp_staff.id})
        self.assertEqual(caught.exception.code, 'audit_immutable')

    def test_write_and_unlink_refused_for_everyone(self):
        event = self._event()
        for user in (self.env.user, self.users['admin']):
            with self.assertRaises(UserError) as caught:
                event.with_user(user).write({'note': 'edited'})
            self.assertEqual(caught.exception.code, 'audit_immutable')
            with self.assertRaises(UserError) as caught:
                event.with_user(user).unlink()
            self.assertEqual(caught.exception.code, 'audit_immutable')
        self.assertTrue(event.exists())

    def test_read_follows_groups_and_company(self):
        event = self._event()
        with self.assertRaises(AccessError):
            event.with_user(self.users['cashier']).read(['action'])
        for group in ('admin', 'reviewer'):
            self.assertEqual(event.with_user(self.users[group]).read(['action'])[0]['action'], 'plan_version_approved')
        other_company_event = audit.log(
            self.env, 'plan_changed', self.env['hr.employee'].create({'name': 'B Staff', 'company_id': self.company_b.id}))
        self.assertFalse(self.env['incentive.audit.event'].with_user(self.users['admin']).search(
            [('id', '=', other_company_event.id)]))

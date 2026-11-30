from odoo import Command
from odoo.tests import tagged

from ..common import GROUPS, M, IncentiveCommon


@tagged('post_install', '-at_install')
class TestGroups(IncentiveCommon):
    """Requirements: FR-SAP-0063, FR-SAP-0065, FR-SAP-0066 (groups, no admin approval right, audited membership)."""

    def test_group_system_user_is_not_implied_into_any_incentive_group(self):
        implied = self.env.ref('base.group_system').all_implied_ids
        for group in GROUPS:
            self.assertNotIn(self.env.ref('%s.group_incentive_%s' % (M, group)), implied, group)

    def test_group_membership_change_is_audited(self):
        user = self.users['executive']
        events = self.env['incentive.audit.event']
        before = events.search_count([('res_id', '=', user.id), ('action', '=', 'access_group_changed')])
        user.write({'group_ids': [Command.link(self.env.ref('%s.group_incentive_detail_viewer' % M).id)]})
        self.assertEqual(events.search_count([('res_id', '=', user.id), ('action', '=', 'access_group_changed')]), before + 1)

    def test_other_write_on_user_writes_no_audit_event(self):
        user = self.users['executive']
        events = self.env['incentive.audit.event']
        before = events.search_count([('res_id', '=', user.id)])
        user.write({'name': 'Renamed Executive'})
        self.assertEqual(events.search_count([('res_id', '=', user.id)]), before)

    def test_one_login_per_employee(self):
        with self.assertRaises(Exception), self.cr.savepoint():
            self.users['admin'].incentive_employee_id = self.emp_staff
            self.env.flush_all()

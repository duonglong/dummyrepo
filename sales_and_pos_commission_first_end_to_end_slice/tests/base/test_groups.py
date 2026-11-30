from psycopg2 import IntegrityError

from odoo import Command
from odoo.tools import mute_logger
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
        last = events.search([('res_id', '=', user.id), ('action', '=', 'access_group_changed')], order='id desc', limit=1)
        self.assertEqual((last.user_id, last.old_values, last.new_values), (
            self.env.user, ['Executive Viewer'], ['Compensation Detail Viewer', 'Executive Viewer']))

    def test_group_membership_change_from_group_side_is_audited(self):
        """Adding and removing a user in the group form's Users tab is audited like a user-side change."""
        user = self.users['executive']
        group = self.env.ref('%s.group_incentive_detail_viewer' % M)
        events = self.env['incentive.audit.event']
        domain = [('res_id', '=', user.id), ('action', '=', 'access_group_changed')]
        before = events.search_count(domain)
        group.write({'user_ids': [Command.link(user.id)]})
        self.assertEqual(events.search_count(domain), before + 1)
        last = events.search(domain, order='id desc', limit=1)
        self.assertIn('Compensation Detail Viewer', last.new_values)
        group.write({'user_ids': [Command.unlink(user.id)]})
        self.assertEqual(events.search_count(domain), before + 2)
        self.env.ref('%s.group_incentive_detail_viewer' % M).write({'name': 'Renamed'})
        self.assertEqual(events.search_count(domain), before + 2)

    def test_other_write_on_user_writes_no_audit_event(self):
        user = self.users['executive']
        events = self.env['incentive.audit.event']
        before = events.search_count([('res_id', '=', user.id)])
        user.write({'name': 'Renamed Executive'})
        self.assertEqual(events.search_count([('res_id', '=', user.id)]), before)

    def test_one_login_per_employee(self):
        with self.assertRaises(IntegrityError), self.cr.savepoint(), mute_logger('odoo.sql_db'):
            self.users['admin'].incentive_employee_id = self.emp_staff
            self.env.flush_all()

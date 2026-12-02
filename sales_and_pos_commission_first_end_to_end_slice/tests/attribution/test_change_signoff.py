"""Own tests of the credit change request and sign-off (EMPTY-33).

Requirements: FR-SAP-0023, BR-SAP-0003, BR-SAP-0004
"""
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import capture as capture_service
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import change as change_service
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

from ..common_m2 import service
from ..test_credit_change_acceptance import ChangeCommon

@tagged('post_install', '-at_install')
class TestChangeSignoff(ChangeCommon):
    """Requirements: FR-SAP-0023, BR-SAP-0003, BR-SAP-0004."""

    def test_request_form_of_the_sales_order_tab_creates_a_pending_change(self):
        """The dialog is filled with Form; its Save button creates the request (the button itself is a screen step)."""
        order = self._captured_order()
        change_model = self.env['incentive.attribution.change'].with_user(self.rep_user).with_context(
            default_source_model='sale.order', default_source_id=order.id)
        form = Form(change_model, view='%s.incentive_attribution_change_view_request' % 'sales_and_pos_commission_first_end_to_end_slice')
        form.reason = 'Rita closed the deal'
        with form.line_ids.new() as line:
            line.employee_id = self.ben
            line.role_id = self._role('deal_owner')
            line.new_share_percent = 50.0
        with form.line_ids.new() as line:
            line.employee_id = self.rep2_emp
            line.role_id = self._role('assisted_by')
            line.new_share_percent = 50.0
        change = form.save()
        self.assertEqual(change.state, 'pending')
        self.assertEqual(change.requester_id, self.rep_user)
        self.assertEqual({l.employee_id: l.old_share_percent for l in change.line_ids}, {self.ben: 100.0, self.rep2_emp: 0.0})
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_a_request_cannot_start_decided_or_as_an_adjustment_by_vals_or_a_forged_key(self):
        order = self._captured_order()
        line = {'employee_id': self.ben.id, 'role_id': self._role('deal_owner').id, 'new_share_percent': 100.0}
        values = {'source_model': 'sale.order', 'source_id': order.id, 'reason': 'x', 'state': 'approved',
                  'approver_id': self.mgr.id, 'is_adjustment': True, 'line_ids': [(0, 0, line)]}
        change = self.env['incentive.attribution.change'].with_user(self.rep_user).with_context(
            **{change_service.ADJUSTMENT_CONTEXT_KEY: True}).create(values)
        self.assertEqual((change.state, change.approver_id, change.is_adjustment), ('pending', self.env['res.users'], False))
        self.assertEqual(change.requester_id, self.rep_user)

    def test_the_request_company_is_the_orders_and_an_unknown_order_is_refused(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self.assertEqual(change.company_id, order.company_id)
        with self.assertRaises(UserError):
            change_service.request(self.env(user=self.rep_user.id), order.browse(order.id + 99999), [], 'x')

    def test_a_user_with_no_link_to_the_order_cannot_ask_for_a_change(self):
        order = self._captured_order()
        with self.assertRaises(AccessError):
            self._request(order, self._fifty_fifty(), user=self.rep2_user)

    def test_direct_edits_of_a_change_or_of_captured_credit_are_refused(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        with self.assertRaises(IncentiveRefusal):
            change.with_user(self.mgr).write({'state': 'approved'})
        with self.assertRaises(IncentiveRefusal):
            change.line_ids[:1].with_user(self.mgr).write({'new_share_percent': 10.0})
        captured = self.env['incentive.attribution'].search([('source_id', '=', order.id), ('state', '=', 'captured')])
        with self.assertRaises(IncentiveRefusal):
            captured.with_user(self.mgr).write({'share_percent': 10.0})
        with self.assertRaises(IncentiveRefusal):
            captured.with_user(self.mgr).unlink()
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_refusal_needs_a_reason_keeps_the_credit_and_is_logged_once(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        with self.assertRaises(UserError):
            service('attribution.change').refuse(change.with_user(self.mgr), self.mgr, '')
        service('attribution.change').refuse(change.with_user(self.mgr), self.mgr, 'Not agreed')
        self.assertEqual((change.state, change.approver_id), ('refused', self.mgr))
        self.assertEqual(self._shares(order), {self.ben: 100.0})
        events = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        self.assertEqual(len(events), 1)
        self.assertEqual(events.new_values['decision'], 'refused')
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'not_pending')

    def test_the_audit_event_holds_old_and_new_splits_requester_approver_and_time(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self._approve(change, self.mgr)
        event = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        self.assertEqual([p['share_percent'] for p in event.old_values['participants']], [100.0])
        self.assertEqual(sorted(p['share_percent'] for p in event.new_values['participants']), [50.0, 50.0])
        self.assertEqual((event.new_values['requester'], event.new_values['approver']), (self.rep_user.name, self.mgr.name))
        self.assertTrue(event.new_values['decided_on'])

    def test_a_person_dropped_from_the_credit_loses_the_row(self):
        order = self._captured_order()
        change = self._request(order, [(self.rep2_emp, 'deal_owner', 100.0)])
        self._approve(change, self.mgr)
        self.assertEqual(self._shares(order), {self.rep2_emp: 100.0})
        self.assertEqual({l.employee_id: (l.old_share_percent, l.new_share_percent) for l in change.line_ids},
                         {self.ben: (100.0, 0.0), self.rep2_emp: (0.0, 100.0)})

    def test_the_manager_must_manage_every_person_affected(self):
        order = self._captured_order()
        change = self._request(order, [(self.ben, 'deal_owner', 50.0), (self.mgr_other_emp, 'assisted_by', 50.0)])
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'no_right')
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_a_roles_the_plan_does_not_allow_never_reach_the_attribution(self):
        order = self._captured_order()
        with self.assertRaises(UserError):
            self._approve(self._request(order, [(self.ben, 'originator', 100.0)]), self.mgr)
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_a_locked_period_accepts_only_the_adjustment_route_and_it_cannot_be_approved_here(self):
        order = self._captured_order()
        self._lock(self._period(2026, 12))
        change = change_service.request(
            self.env(user=self.rep_user.id), order,
            [{'employee_id': self.ben.id, 'role_id': self._role('deal_owner').id, 'share_percent': 60.0}],
            'Late fix', adjustment=True)
        self.assertTrue(change.is_adjustment)
        self.assertEqual(change.reason_code_id.code, 'ATTRIBUTION_CHANGE')
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'adjustment_route')
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_a_period_locked_after_the_request_refuses_the_approval(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self._lock(self._period(2026, 12))
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'period_locked')
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_a_request_in_a_locked_period_carries_the_period_locked_code(self):
        order = self._captured_order()
        self._lock(self._period(2026, 12))
        with self.assertRaises(IncentiveRefusal) as caught:
            self._request(order, self._fifty_fifty())
        self.assertEqual(caught.exception.code, 'period_locked')

    def test_forged_old_shares_or_line_commands_other_than_new_lines_are_refused(self):
        order = self._captured_order()
        base = {'source_model': 'sale.order', 'source_id': order.id, 'reason': 'x'}
        line = {'employee_id': self.ben.id, 'role_id': self._role('deal_owner').id, 'new_share_percent': 50.0}
        model = self.env['incentive.attribution.change'].with_user(self.rep_user)
        with self.assertRaises(IncentiveRefusal):
            model.create(dict(base, line_ids=[(0, 0, dict(line, old_share_percent=7.0))]))
        with self.assertRaises(IncentiveRefusal):
            model.create(dict(base, line_ids=[(1, 1, line)]))
        with self.assertRaises(IncentiveRefusal):
            model.create(dict(base, line_ids=[(4, 1)]))

    def test_the_audit_event_logs_every_credit_group_superseded(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self._approve(change, self.mgr)
        event = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        self.assertEqual({(p['employee_id'], p['share_percent']) for p in event.old_values['participants']},
                         {(self.ben.id, 100.0)})
        self.assertTrue(all('version_id' in p and 'line_id' in p for p in event.old_values['participants']))

    def test_a_sales_team_leader_signs_off_when_the_employee_has_no_direct_manager(self):
        order = self._captured_order()
        self.ben.parent_id = False
        self.rep2_emp.parent_id = False
        team = self.env['crm.team'].create({'name': 'Team Ben', 'user_id': self.mgr.id})
        for employee in self.ben | self.rep2_emp:
            self.env['crm.team.member'].create({'crm_team_id': team.id, 'user_id': employee.user_id.id})
        change = self._request(order, self._fifty_fifty())
        self.assertIn(change, self.env['incentive.attribution.change'].with_user(self.mgr).search([]))
        self._approve(change, self.mgr)
        self.assertEqual(self._shares(order), {self.ben: 50.0, self.rep2_emp: 50.0})

    def _line_split_order(self):
        """Ben (manager Eva) credited on one line group, Dana (manager of the other manager) on a second one."""
        order = self._captured_order()
        first = self.env['incentive.attribution'].search([('source_id', '=', order.id), ('state', '=', 'captured')])
        second = {
            'company_id': first.company_id.id, 'state': 'captured', 'version_id': first.version_id.id,
            'source_model': first.source_model, 'source_id': first.source_id, 'line_id': first.line_id + 1,
            'employee_id': self.mgr_other_emp.id, 'role_id': self._role('assisted_by').id, 'share_percent': 100.0,
            'origin': 'explicit'}
        self.env['incentive.attribution'].with_context(
            **{capture_service.CAPTURE_CONTEXT_KEY: capture_service.CAPTURE_SENTINEL}).create(second)
        return order

    def test_the_audit_event_logs_the_old_credit_of_two_line_groups(self):
        """Requirements: FR-SAP-0023. S2-1."""
        order = self._line_split_order()
        change = self._request(order, [(self.ben, 'deal_owner', 100.0)])
        self.mgr_other_emp.parent_id = self.eva
        self._approve(change, self.mgr)
        event = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        self.assertEqual({p['employee_id'] for p in event.old_values['participants']},
                         {self.ben.id, self.mgr_other_emp.id})

    def test_every_person_of_every_credit_group_is_a_line_and_must_be_managed_by_the_approver(self):
        """Requirements: FR-SAP-0023, BR-SAP-0004. Q7: the second group's person is checked, no raw AccessError."""
        order = self._line_split_order()
        change = self._request(order, [(self.ben, 'deal_owner', 100.0)])
        self.assertEqual({l.employee_id for l in change.line_ids}, {self.ben, self.mgr_other_emp})
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'no_right')
        self.assertEqual(self._shares(order), {self.ben: 100.0, self.mgr_other_emp: 100.0})

    def test_a_refusal_logs_the_whole_current_credit(self):
        """Requirements: FR-SAP-0023. S2-2."""
        order = self._line_split_order()
        change = self._request(order, [(self.ben, 'deal_owner', 100.0)])
        self.mgr_other_emp.parent_id = self.eva
        change_service.refuse(change.with_user(self.mgr), self.mgr, 'no')
        event = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        self.assertEqual({p['employee_id'] for p in event.old_values['participants']},
                         {self.ben.id, self.mgr_other_emp.id})

    def test_a_supervisor_cannot_request_a_change_on_another_stores_pos_order(self):
        """Requirements: FR-SAP-0023, FR-SAP-0025. S2-3."""
        self.sup.write({'group_ids': [Command.link(self.env.ref('point_of_sale.group_pos_user').id)]})
        mine = self._paid_pos_order_no_employee(day='2026-12-05', price=11.0)
        other = self._paid_pos_order_no_employee(day='2026-12-05', price=12.0)
        self.sup.incentive_pos_config_ids = mine.config_id
        other.config_id = self.env['pos.config'].create({'name': 'Other store'})
        env = self.env(user=self.sup.id)
        self.assertEqual(change_service.source_of(env, 'pos.order', mine.id), mine)
        with self.assertRaises(AccessError):
            change_service.source_of(env, 'pos.order', other.id)

    def test_the_request_header_keeps_known_keys_only(self):
        """Requirements: FR-SAP-0023. Q9: a forged stored Employee column is dropped."""
        order = self._captured_order()
        line = {'employee_id': self.ben.id, 'role_id': self._role('deal_owner').id, 'new_share_percent': 100.0}
        change = self.env['incentive.attribution.change'].with_user(self.rep_user).create({
            'source_model': 'sale.order', 'source_id': order.id, 'reason': 'x', 'line_ids': [(0, 0, line)],
            'employee_id': self.rep2_emp.id})
        self.assertEqual(change.employee_id, self.ben)

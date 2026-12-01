"""Acceptance tests of EMPTY-33 (credit changes with manager sign-off, the attribution gap list).

Requirements: BR-SAP-0003, FR-SAP-0023, FR-SAP-0025
Scenarios: SC-SAP-0023-1, SC-SAP-0025-1

Names the design leaves open (decided here, in the module note):
- services.attribution.change.request(env, record, participants, reason) returns the pending
  incentive.attribution.change; participants is a list of dicts {employee_id, role_id, share_percent};
  the requester is env.user. services.attribution.change.approve(change, user) applies it. The change
  holds requester_id, approver_id, decided_on, reason, state (pending / approved / refused) and line_ids
  (incentive.attribution.change.line: employee_id, old_share_percent, new_share_percent);
- one incentive.audit.event on the change is written per decision;
- a request for a source in a locked period is refused with a UserError that names ATTRIBUTION_CHANGE
  (the adjustment route itself arrives with a later task);
- services.attribution.gaps.gaps(env, period) returns rows (dicts or records) with res_model, res_id and
  reason ('no employee'); assigning an employee is a change request, and once it is approved the order
  leaves the list. The Approve and Refuse buttons and the reason field are a view step the build covers.
"""
from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

from .common_m2 import M, M2Common, get, service


class ChangeCommon(M2Common):

    def _role(self, code):
        return self.env.ref('%s.role_%s' % (M, code))

    def _version(self):
        self._periods()
        return self._plan(
            'sales_rep', [self._flat(2.0)], milestone='so_confirmed', basis='order_amount',
            budget_amount=100000.0, split_cap_percent=100.0, line_level_split=False,
            allowed_role_ids=[Command.set((self._role('deal_owner') | self._role('assisted_by')).ids)],
            precedence_ids=[Command.clear(), Command.create({'sequence': 10, 'source': 'explicit'}),
                            Command.create({'sequence': 20, 'source': 'salesperson'})])

    def _captured_order(self):
        """An order of Ben captured 100% to Ben."""
        version = self._version()
        product = self._product('Changed item', 1000.0)
        order = self._sale_order(self.rep_user, [(product, 1, 1000.0, 0.0, 0.0)], day='2026-12-02')
        attributions = service('attribution.capture').capture(self.env, order, version)
        self.assertEqual({a.employee_id: a.share_percent for a in attributions}, {self.ben: 100.0})
        return order

    def _request(self, order, parts, user=None, reason='Dana closed the deal'):
        participants = [{'employee_id': e.id, 'role_id': self._role(role).id, 'share_percent': share}
                        for e, role, share in parts]
        return service('attribution.change').request(
            self.env(user=(user or self.rep_user).id), order, participants, reason)

    def _approve(self, change, user):
        return service('attribution.change').approve(change.with_user(user), user)

    def _shares(self, order):
        attributions = self.env['incentive.attribution'].search([
            ('source_model', '=', order._name), ('source_id', '=', order.id)])
        return {a.employee_id: a.share_percent for a in attributions}

    def _fifty_fifty(self):
        return [(self.ben, 'deal_owner', 50.0), (self.rep2_emp, 'assisted_by', 50.0)]


@tagged('post_install', '-at_install')
class TestCreditChangeAcceptance(ChangeCommon):
    """Requirements: FR-SAP-0023, BR-SAP-0003. Scenario: SC-SAP-0023-1."""

    def test_change_waits_for_sign_off_and_earnings_stay_on_ben(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self.assertEqual(change.state, 'pending')
        self.assertEqual(self._shares(order), {self.ben: 100.0})
        self.assertEqual(change.reason, 'Dana closed the deal')

    def test_manager_sign_off_applies_the_new_shares_and_logs_both_splits(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self._approve(change, self.mgr)
        self.assertEqual(self._shares(order), {self.ben: 50.0, self.rep2_emp: 50.0})
        self.assertEqual(change.state, 'approved')
        self.assertEqual(change.requester_id, self.rep_user)
        self.assertEqual(change.approver_id, self.mgr)
        self.assertTrue(change.decided_on)
        old = {l.employee_id: l.old_share_percent for l in change.line_ids}
        new = {l.employee_id: l.new_share_percent for l in change.line_ids}
        self.assertEqual(old.get(self.ben), 100.0)
        self.assertEqual(new, {self.ben: 50.0, self.rep2_emp: 50.0})

    def test_one_audit_event_is_written_per_decision(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        self._approve(change, self.mgr)
        events = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.attribution.change'), ('res_id', '=', change.id)])
        decisions = events.filtered(lambda e: e.new_values or e.old_values)
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions.user_id, self.mgr)
        self.assertIn('Dana closed the deal', '%s %s' % (decisions.note or '', decisions.new_values or ''))

    def test_requester_cannot_approve_the_own_change(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty(), user=self.mgr)
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr)
        self.assertEqual(caught.exception.code, 'self_approval')
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_the_employee_paid_cannot_approve(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        with self.assertRaises(IncentiveRefusal):
            self._approve(change, self.rep_user)

    def test_a_manager_of_other_people_cannot_approve(self):
        order = self._captured_order()
        change = self._request(order, self._fifty_fifty())
        with self.assertRaises(IncentiveRefusal) as caught:
            self._approve(change, self.mgr_other)
        self.assertEqual(caught.exception.code, 'no_right')
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_new_shares_over_the_cap_never_reach_the_attribution(self):
        order = self._captured_order()
        with self.assertRaises((ValidationError, UserError)):
            change = self._request(order, [(self.ben, 'deal_owner', 70.0), (self.rep2_emp, 'assisted_by', 40.0)])
            self._approve(change, self.mgr)
        self.assertEqual(self._shares(order), {self.ben: 100.0})

    def test_change_in_a_locked_period_is_refused_with_the_adjustment_hint(self):
        order = self._captured_order()
        self._lock(self._period(2026, 12))
        with self.assertRaises(UserError) as caught:
            self._request(order, self._fifty_fifty())
        self.assertIn('ATTRIBUTION_CHANGE', str(caught.exception))
        self.assertEqual(self._shares(order), {self.ben: 100.0})


@tagged('post_install', '-at_install')
class TestAttributionGapsAcceptance(ChangeCommon):
    """Requirements: FR-SAP-0025. Scenario: SC-SAP-0025-1."""

    def _rows(self, period=None):
        rows = service('attribution.gaps').gaps(self.env, period or self._period(2026, 12))
        return [(get(r, 'res_model'), get(r, 'res_id'), get(r, 'reason')) for r in rows]

    def test_paid_pos_order_without_an_employee_is_listed(self):
        self._periods()
        order = self._paid_pos_order_no_employee(day='2026-12-05')
        self.assertIn(('pos.order', order.id, 'no employee'), self._rows())

    def test_attributed_pos_order_is_not_listed(self):
        self._periods()
        order = self._pos_order(self.anna, [(self._product('Fine item', 50.0), 1, 0.0)], day='2026-12-05')
        self.assertNotIn(order.id, [r[1] for r in self._rows() if r[0] == 'pos.order'])

    def test_sales_order_without_a_salesperson_is_listed(self):
        self._periods()
        product = self._product('Orphan item', 100.0)
        order = self._sale_order(self.env['res.users'], [(product, 1, 100.0, 0.0, 0.0)], day='2026-12-06')
        self.assertIn(('sale.order', order.id, 'no employee'), self._rows())

    def test_order_of_another_period_is_not_listed(self):
        self._periods()
        order = self._paid_pos_order_no_employee(day='2026-11-05')
        self.assertNotIn(order.id, [r[1] for r in self._rows() if r[0] == 'pos.order'])

    def test_assigned_order_leaves_the_list_after_the_manager_signs_off(self):
        version = self._version()
        order = self._paid_pos_order_no_employee(day='2026-12-05')
        self.assertIn(('pos.order', order.id, 'no employee'), self._rows())
        change = service('attribution.change').request(
            self.env(user=self.sup.id), order,
            [{'employee_id': self.anna.id, 'role_id': self._role('pos_cashier').id, 'share_percent': 100.0}],
            'Cashier was missing at the till')
        self.assertIn(('pos.order', order.id, 'no employee'), self._rows(), 'still listed while pending')
        service('attribution.change').approve(change.with_user(self.mgr), self.mgr)
        self.assertNotIn(order.id, [r[1] for r in self._rows() if r[0] == 'pos.order'])
        self.assertTrue(version)

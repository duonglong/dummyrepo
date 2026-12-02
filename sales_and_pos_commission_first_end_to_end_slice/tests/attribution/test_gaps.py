"""Own tests of the attribution gap list and its Assign employee action (EMPTY-33).

Requirements: FR-SAP-0025, FR-SAP-0023
"""
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..common_m2 import get, service
from ..test_credit_change_acceptance import ChangeCommon


@tagged('post_install', '-at_install')
class TestGaps(ChangeCommon):
    """Requirements: FR-SAP-0025."""

    def _reasons(self, model='pos.order'):
        rows = service('attribution.gaps').gaps(self.env, self._period(2026, 12))
        return {(get(r, 'res_id'), get(r, 'reason')) for r in rows if get(r, 'res_model') == model}

    def test_an_order_without_a_session_or_a_store_is_listed_for_each_missing_piece(self):
        self._periods()
        order = self._pos_order(self.anna, [(self._product('Stray item', 10.0), 1, 0.0)], day='2026-12-05')
        order.write({'session_id': False})
        order.write({'config_id': False})
        self.assertEqual(self._reasons(), {(order.id, 'no session'), (order.id, 'no store')})

    def test_a_period_that_is_not_open_lists_nothing(self):
        self._periods()
        self._paid_pos_order_no_employee(day='2026-12-05')
        self._set_period_state(self._period(2026, 12), 'frozen')
        self.assertEqual(service('attribution.gaps').gaps(self.env, self._period(2026, 12)), [])

    def test_assign_employee_creates_a_pending_change_and_the_row_stays_until_sign_off(self):
        self._version()
        order = self._paid_pos_order_no_employee(day='2026-12-05')
        Gap = self.env['incentive.attribution.gap'].with_user(self.sup)
        gap = Gap.create({'res_model': 'pos.order', 'res_id': order.id, 'reason': 'no employee'})
        with self.assertRaises(UserError):
            gap.action_assign_employee()
        gap.write({'employee_id': self.anna.id, 'note': 'Cashier was missing'})
        action = gap.action_assign_employee()
        change = self.env['incentive.attribution.change'].browse(action['domain'][0][2])
        self.assertEqual((change.state, change.requester_id, change.pos_config_id), ('pending', self.sup, self.config))
        self.assertIn((order.id, 'no employee'), self._reasons())
        service('attribution.change').approve(change.with_user(self.mgr), self.mgr)
        self.assertNotIn((order.id, 'no employee'), self._reasons())

    def test_opening_the_list_shows_the_gaps_of_the_open_period(self):
        self._periods()
        # the list reads POS orders as the supervisor: a supervisor works the till, so holds the POS right
        self.sup.write({'group_ids': [Command.link(self.env.ref('point_of_sale.group_pos_user').id)]})
        order = self._paid_pos_order_no_employee(day='2026-12-05')
        self.env['incentive.attribution.gap'].with_user(self.sup).action_open_gaps()
        rows = self.env['incentive.attribution.gap'].with_user(self.sup).search([])
        self.assertIn((order.id, 'no employee'), {(r.res_id, r.reason) for r in rows if r.res_model == 'pos.order'})

    def test_a_supervisor_is_listed_the_gaps_of_their_own_stores_only(self):
        self._periods()
        self.sup.write({'group_ids': [Command.link(self.env.ref('point_of_sale.group_pos_user').id)]})
        mine = self._paid_pos_order_no_employee(day='2026-12-05', price=11.0)
        other = self._paid_pos_order_no_employee(day='2026-12-05', price=12.0)
        self.sup.incentive_pos_config_ids = mine.config_id
        other.config_id = self.env['pos.config'].create({'name': 'Other store'})
        rows = service('attribution.gaps').gaps(self.env(user=self.sup.id), self._period(2026, 12))
        self.assertEqual({get(r, 'res_id') for r in rows if get(r, 'res_model') == 'pos.order'}, {mine.id})

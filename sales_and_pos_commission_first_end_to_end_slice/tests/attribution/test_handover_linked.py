"""Handover log, access to participants and linked POS and sales orders.

Requirements: FR-SAP-0024, FR-SAP-0034
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestHandoverLinked(AttributionCommon):
    """Requirements: FR-SAP-0034, FR-SAP-0024."""

    def test_handover_event_holds_both_salespeople(self):
        order = self._order(self.rep_user)
        order.user_id = self.rep2_user
        event = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'sale.order'), ('res_id', '=', order.id), ('action', '=', 'ownership_handover')])
        self.assertEqual((event.old_values['user_id'], event.new_values['user_id']),
                         (self.rep_user.id, self.rep2_user.id))

    def test_a_change_after_the_credit_was_captured_is_not_logged_as_handover(self):
        order = self._order(self.rep_user)
        self._capture(order, self._sales_version())
        order.user_id = self.rep2_user
        self.assertFalse(self.env['incentive.audit.event'].search([
            ('res_id', '=', order.id), ('action', '=', 'ownership_handover')]))

    def test_the_same_salesperson_written_again_is_not_a_handover(self):
        order = self._order(self.rep_user)
        order.user_id = self.rep_user
        self.assertFalse(self.env['incentive.audit.event'].search([
            ('res_id', '=', order.id), ('action', '=', 'ownership_handover')]))

    def test_a_rep_reads_participants_of_own_orders_only(self):
        own, other = self._order(self.rep_user), self._order(self.rep2_user)
        own.incentive_participant_ids = [self._participant(self.rep2_emp, 'assisted_by', 30.0)]
        other.incentive_participant_ids = [self._participant(self.anna, 'assisted_by', 30.0)]
        self.assertEqual(own.incentive_participant_ids.with_user(self.rep_user).share_percent, 30.0)
        with self.assertRaises(AccessError):
            other.incentive_participant_ids.with_user(self.rep_user).read(['share_percent'])

    def test_a_partly_settled_sales_order_keeps_its_credit(self):
        sale = self._order(lines=2)
        pos = self._pos_order(self.anna, [(sale.order_line[0].product_id, 1, 0.0)])
        pos.lines.write({'sale_order_origin_id': sale.id, 'sale_order_line_id': sale.order_line[0].id})
        self.assertEqual(len(self._capture(sale, self._pos_version('salesperson'))), 1)

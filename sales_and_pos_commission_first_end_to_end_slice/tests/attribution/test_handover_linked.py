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

    def _partly_linked(self):
        """A two-line sales order of which the till settles the first line only."""
        sale = self._order(lines=2)
        first, second = sale.order_line.sorted('id')
        pos = self._pos_order(self.anna, [(first.product_id, 1, 0.0)])
        pos.lines.write({'sale_order_origin_id': sale.id, 'sale_order_line_id': first.id})
        return sale, pos, first, second

    def test_a_partly_settled_sales_order_counts_its_other_line_under_a_pos_milestone(self):
        """Requirements: FR-SAP-0024. The settled line is credited on the POS order alone."""
        sale, pos, first, second = self._partly_linked()
        version = self._pos_version('salesperson', 'cashier')
        self.assertEqual({a.line_id for a in self._capture(sale, version)}, {second.id})
        self.assertEqual({a.line_id for a in self._capture(pos, version)}, {0})

    def test_a_partly_settled_sales_order_keeps_its_settled_line_under_a_sales_milestone(self):
        """Requirements: FR-SAP-0024. The sales order counts both lines; the POS order earns nothing on its line."""
        sale, pos, first, second = self._partly_linked()
        version = self._sales_version('salesperson', 'cashier')
        self.assertEqual({a.line_id for a in self._capture(sale, version)}, {0})
        self.assertFalse(self._capture(pos, version))

    def test_a_mixed_pos_order_earns_on_its_new_line_only_under_a_sales_milestone(self):
        """Requirements: FR-SAP-0024."""
        sale = self._order()
        new_product = self._product('New at the till', 40.0)
        pos = self._pos_order(self.anna, [(sale.order_line.product_id, 1, 0.0), (new_product, 1, 0.0)])
        settled, fresh = pos.lines.sorted('id')
        settled.write({'sale_order_origin_id': sale.id, 'sale_order_line_id': sale.order_line.id})
        credited = self._capture(pos, self._sales_version('cashier'))
        self.assertEqual({a.line_id for a in credited}, {fresh.id})

    def test_deleting_a_cancelled_order_keeps_its_captured_credit(self):
        """Requirements: BR-SAP-0003. Native deletion of a cancelled order must not erase captured credit."""
        order = self._order(self.rep_user)
        order.incentive_participant_ids = [self._participant(self.rep2_emp, 'assisted_by', 30.0)]
        credit = self._capture(order, self._sales_version())
        order_id = order.id
        order._action_cancel()
        order.unlink()
        self.assertTrue(credit.exists())
        self.assertEqual(credit.source_id, order_id)
        self.assertFalse(self.env['incentive.attribution'].search([
            ('state', '=', 'participant'), ('source_id', '=', order_id)]))

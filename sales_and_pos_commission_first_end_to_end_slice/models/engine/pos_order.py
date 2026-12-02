from odoo import models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import ingest


class PosOrder(models.Model):
    _inherit = 'pos.order'

    def action_pos_order_paid(self):
        """Run the native payment, then queue one source event for the order.

        Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
        """
        result = super().action_pos_order_paid()
        with ingest.guarded():
            for order in self:
                event_type = 'pos_refund' if order.lines.refunded_orderline_id else 'pos_paid'
                ingest.record_event(self.env, event_type, order, order.date_order, order.amount_paid)
        return result

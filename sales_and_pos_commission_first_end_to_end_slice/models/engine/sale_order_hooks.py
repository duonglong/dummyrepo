from odoo import models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import ingest


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        """Confirm natively, then queue one source event per order.

        Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
        """
        result = super().action_confirm()
        with ingest.guarded():
            for order in self:
                ingest.record_event(self.env, 'so_confirmed', order, order.date_order, occurrence=True)
        return result

    def _action_cancel(self):
        """Cancel natively, then queue one source event per order.

        Requirements: FR-SAP-0039, BR-SAP-0010
        """
        result = super()._action_cancel()
        with ingest.guarded():
            for order in self:
                ingest.record_event(self.env, 'so_cancelled', order, order.date_order, occurrence=True)
        return result

from odoo import models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import ingest

CUSTOMER_DOCUMENTS = ('out_invoice', 'out_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        """Post natively, then queue one source event per customer invoice or credit note posted.

        Requirements: FR-SAP-0039, BR-SAP-0010
        """
        posted = super()._post(soft=soft)
        with ingest.guarded():
            for move in posted.filtered(lambda m: m.move_type in CUSTOMER_DOCUMENTS):
                ingest.record_event(self.env, 'posted', move, move.invoice_date or move.date)
        return posted

    def _compute_payment_state(self):
        """Compute natively, then queue an event for each customer document whose payment state changed.

        The key carries the residual in cents, so two payments of one invoice are two events.

        Requirements: FR-SAP-0039, BR-SAP-0010
        """
        stored = [move.id for move in self if isinstance(move.id, int)]
        before = {}
        with ingest.guarded():
            if stored:
                self.env.cr.execute('SELECT id, payment_state FROM account_move WHERE id = ANY(%s)', (stored,))
                # a row still without a payment state is being created: its first computation is no change
                before = {move_id: state for move_id, state in self.env.cr.fetchall() if state}
        super()._compute_payment_state()
        with ingest.guarded():
            for move in self.filtered(lambda m: m.id in before and m.move_type in CUSTOMER_DOCUMENTS):
                if move.payment_state != before[move.id]:
                    ingest.record_event(self.env, ingest.PAYMENT_CHANGED, move, move.date,
                                        key_suffix=ingest.payment_key_suffix(move))

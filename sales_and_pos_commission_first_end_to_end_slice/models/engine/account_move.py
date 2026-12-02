from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import ingest

CUSTOMER_DOCUMENTS = ('out_invoice', 'out_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        """Post natively, then queue one source event per customer invoice or credit note posted.

        A credit note that reverses an invoice is a refund event, any other document an invoice event.

        Requirements: FR-SAP-0039, BR-SAP-0010
        """
        posted = super()._post(soft=soft)
        with ingest.guarded():
            for move in posted.filtered(lambda m: m.move_type in CUSTOMER_DOCUMENTS):
                event_type = 'refund_posted' if move.move_type == 'out_refund' and move.reversed_entry_id else 'inv_posted'
                ingest.record_event(self.env, event_type, move, move.invoice_date or move.date, occurrence=True)
        return posted

    def _compute_payment_state(self):
        """Compute natively, then queue an event for each customer document whose residual changed.

        The key carries the residual in cents, so two payments of one invoice are two events even when
        the payment state stays "partial"; the same residual again later (paid, unreconciled, paid)
        is a new occurrence.

        Requirements: FR-SAP-0039, BR-SAP-0010
        """
        stored = [move.id for move in self if isinstance(move.id, int) and move.move_type in CUSTOMER_DOCUMENTS]
        before = {}
        with ingest.guarded():
            if stored:
                with self.env.cr.savepoint(flush=False):
                    self.env.cr.execute(
                        'SELECT id, amount_residual FROM account_move '
                        "WHERE id = ANY(%s) AND state = 'posted' AND payment_state IS NOT NULL", (stored,))
                    # a draft or new row has no earlier payment state: its first computation is no change
                    before = dict(self.env.cr.fetchall())
        super()._compute_payment_state()
        # precommit.data is emptied on a rollback or a rolled back flushing savepoint; cr.cache is not
        queued = self.env.cr.precommit.data.setdefault('incentive_payment_residuals', {})
        with ingest.guarded():
            for move in self.filtered(lambda m: m.id in before):
                cents = ingest.residual_cents(move.amount_residual)
                # the compute may run again before the flush: the residual the transaction already queued is no new event
                if cents != ingest.residual_cents(before[move.id]) and queued.get(move.id) != cents:
                    queued[move.id] = cents
                    ingest.record_event(self.env, ingest.PAYMENT_CHANGED, move, fields.Date.context_today(move),
                                        move.amount_total - move.amount_residual,
                                        key_suffix=ingest.payment_key_suffix(move), occurrence=True)

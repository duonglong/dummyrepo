from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant'), ('order_line_id', '=', False)],
        help="People who share the credit of this order. Leave empty to credit by the plan's credit order.")

    def unlink(self):
        """Delete the participants of the orders with them; captured credit stays, by its source fields.

        Requirements: BR-SAP-0003
        """
        # sudo: whoever may delete the order may lack the incentive right; only its own participants are removed.
        self.env['incentive.attribution'].sudo().search([
            ('state', '=', 'participant'), ('order_id', 'in', self.ids)]).unlink()
        return super().unlink()

    def write(self, vals):
        """Write orders; a change of salesperson before credit is captured is logged.

        Requirements: FR-SAP-0034
        """
        if 'user_id' not in vals:
            return super().write(vals)
        previous = {order.id: order.user_id for order in self}
        result = super().write(vals)
        captured = self._incentive_credit_captured_ids()
        for order in self.filtered(lambda order: order.id not in captured and previous[order.id] != order.user_id):
            order._log_incentive_handover(previous[order.id], order.user_id)
        return result

    def _incentive_credit_captured_ids(self):
        """Return the ids of these orders whose credit was captured already (after that, changes need a sign-off)."""
        # sudo: a plain user may not read credit of others; only which orders have captured credit is read.
        return set(self.env['incentive.attribution'].sudo().search_fetch(
            [('state', '=', 'captured'), ('source_model', '=', 'sale.order'), ('source_id', 'in', self.ids)],
            ['source_id']).mapped('source_id'))

    def _log_incentive_handover(self, old, new):
        """Write the previous and new salesperson in the chatter and in the audit trail."""
        self.ensure_one()
        self.message_post(body=self.env._(
            "Salesperson changed from %(old)s to %(new)s", old=old.name or '-', new=new.name or '-'))
        audit.log(self.env, 'ownership_handover', self,
                  old={'user_id': old.id, 'name': old.name}, new={'user_id': new.id, 'name': new.name},
                  note=self.env._("Salesperson handover before the credit was captured"))

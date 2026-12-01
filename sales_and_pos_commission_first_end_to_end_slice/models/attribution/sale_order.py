from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant'), ('order_line_id', '=', False)],
        help="People who share the credit of this order. Leave empty to credit by the plan's credit order.")

    def write(self, vals):
        """Write orders; a change of salesperson before credit is captured is logged.

        Requirements: FR-SAP-0034
        """
        if 'user_id' not in vals:
            return super().write(vals)
        previous = {order.id: order.user_id for order in self}
        result = super().write(vals)
        for order in self:
            old, new = previous[order.id], order.user_id
            if old != new and not order._incentive_credit_captured():
                order._log_incentive_handover(old, new)
        return result

    def _incentive_credit_captured(self):
        """Tell whether credit of this order was captured already (after that, changes need a sign-off)."""
        # sudo: a plain user may not read credit of others; only the existence is read.
        return bool(self.env['incentive.attribution'].sudo().search_count([
            ('state', '=', 'captured'), ('source_model', '=', 'sale.order'), ('source_id', '=', self.id)], limit=1))

    def _log_incentive_handover(self, old, new):
        """Write the previous and new salesperson in the chatter and in the audit trail."""
        self.ensure_one()
        self.message_post(body=self.env._(
            "Salesperson changed from %(old)s to %(new)s", old=old.name or '-', new=new.name or '-'))
        audit.log(self.env, 'ownership_handover', self,
                  old={'user_id': old.id, 'name': old.name}, new={'user_id': new.id, 'name': new.name},
                  note=self.env._("Salesperson handover before the credit was captured"))

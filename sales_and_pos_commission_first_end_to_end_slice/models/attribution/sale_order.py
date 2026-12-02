from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import participants
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit

GROUP = 'sales_and_pos_commission_first_end_to_end_slice.group_incentive_'


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant'), ('order_line_id', '=', False)],
        help="People who share the credit of this order. Leave empty to credit by the plan's credit order.")

    incentive_participants_editable = fields.Boolean(
        compute='_compute_incentive_participants_editable',
        help="Whether you may enter the participants of this order and of its lines.")

    @api.depends_context('uid')
    @api.depends('user_id', 'team_id')
    def _compute_incentive_participants_editable(self):
        """Tell, for the current user, whether the participants of each order may be entered.

        Requirements: FR-SAP-073
        """
        user = self.env.user
        is_admin = user.has_group(GROUP + 'admin')
        is_rep = user.has_group(GROUP + 'sales_rep')
        is_manager = user.has_group(GROUP + 'sales_manager')
        for order in self:
            manager_users = order.team_id.user_id | order.user_id.employee_id.parent_id.user_id
            order.incentive_participants_editable = bool(
                is_admin or (is_rep and order.user_id == user) or (is_manager and (order.user_id == user or user in manager_users)))

    @api.constrains('incentive_participant_ids')
    def _check_incentive_participants(self):
        """Refuse order participants the plans' roles or cap do not allow.

        Requirements: FR-SAP-0022, FR-SAP-073
        """
        for order in self:
            participants.check_participants(order)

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
        if 'incentive_participant_ids' in vals:
            self._refuse_participants_after_capture()
        if 'user_id' not in vals:
            return super().write(vals)
        previous = {order.id: order.user_id for order in self}
        result = super().write(vals)
        captured = self._incentive_credit_captured_ids()
        for order in self.filtered(lambda order: order.id not in captured and previous[order.id] != order.user_id):
            order._log_incentive_handover(previous[order.id], order.user_id)
        return result

    def _refuse_participants_after_capture(self):
        """Refuse a direct change of participants once the credit of an order is captured: a change request is needed."""
        captured = self._incentive_credit_captured_ids()
        if captured.intersection(self.ids):
            raise UserError(self.env._(
                "The credit of this order is already captured: ask for a credit change that a manager signs off."))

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

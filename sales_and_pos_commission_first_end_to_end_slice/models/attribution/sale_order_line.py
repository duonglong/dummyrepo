from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_line_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant')],
        help="People who share the credit of this line when the plan allows a split by line.")

    def unlink(self):
        """Delete the participants of the lines with them; captured credit stays, by its source fields.

        Requirements: BR-SAP-0003
        """
        # sudo: whoever may delete the line may lack the incentive right; only its own participants are removed.
        self.env['incentive.attribution'].sudo().search([
            ('state', '=', 'participant'), ('order_line_id', 'in', self.ids)]).unlink()
        return super().unlink()

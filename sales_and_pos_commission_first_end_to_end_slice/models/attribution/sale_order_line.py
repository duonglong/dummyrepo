from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_line_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant')],
        help="People who share the credit of this line when the plan allows a split by line.")

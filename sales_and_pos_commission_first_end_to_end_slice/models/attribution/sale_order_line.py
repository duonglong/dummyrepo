from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import participants


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    incentive_participant_ids = fields.One2many(
        'incentive.attribution', 'order_line_id', string='Incentive Participants', copy=False,
        domain=[('state', '=', 'participant')],
        help="People who share the credit of this line when the plan allows a split by line.")

    incentive_participants_summary = fields.Char(
        compute='_compute_incentive_participants_summary',
        help="Who shares the credit of this line; the order's participants when the line has none.")

    @api.depends('incentive_participant_ids.employee_id', 'incentive_participant_ids.share_percent')
    def _compute_incentive_participants_summary(self):
        """Name the participants of each line, or say the order's participants apply when it has none.

        Requirements: FR-SAP-073
        """
        for line in self:
            if line.display_type or not line.order_id.incentive_participants_editable:
                line.incentive_participants_summary = False
                continue
            line.incentive_participants_summary = ', '.join(
                '%s %s%%' % (row.employee_id.name, format(row.share_percent, 'g'))
                for row in line.incentive_participant_ids) or self.env._("Order's participants")

    @api.constrains('incentive_participant_ids')
    def _check_incentive_participants(self):
        """Refuse line participants the plans' roles or cap do not allow, by the rules of the order's participants.

        Requirements: FR-SAP-0022, FR-SAP-073
        """
        for line in self:
            participants.check_participants(line.order_id, line)

    def write(self, vals):
        """Write lines; participants of a line whose order has captured credit are not written directly.

        Requirements: FR-SAP-073
        """
        if 'incentive_participant_ids' in vals:
            self.order_id._refuse_participants_after_capture()
        return super().write(vals)

    def unlink(self):
        """Delete the participants of the lines with them; captured credit stays, by its source fields.

        Requirements: BR-SAP-0003
        """
        # sudo: whoever may delete the line may lack the incentive right; only its own participants are removed.
        self.env['incentive.attribution'].sudo().search([
            ('state', '=', 'participant'), ('order_line_id', 'in', self.ids)]).unlink()
        return super().unlink()

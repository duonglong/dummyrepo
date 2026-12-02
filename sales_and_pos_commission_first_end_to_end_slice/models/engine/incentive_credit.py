from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal


class IncentiveCredit(models.Model):
    """The share of a sale credited to one participant for one source line, event and plan version.

    Requirements: FR-SAP-0040, BR-SAP-0002
    """
    _name = 'incentive.credit'
    _description = 'Incentive Credit'
    _order = 'id desc'
    _check_company_auto = True

    credit_key = fields.Char(
        required=True, copy=False, readonly=True,
        help="Source line, event, plan version and participant: one credit for each.")
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company, index=True)
    period_id = fields.Many2one('incentive.period', string='Period', index=True, check_company=True)
    version_id = fields.Many2one('incentive.plan.version', string='Plan Version', ondelete='restrict', index=True)
    source_model = fields.Char(required=True)
    source_id = fields.Many2oneReference(string='Source', model_field='source_model', required=True)
    source_line_model = fields.Char()
    source_line_id = fields.Integer(string='Source Line')
    pos_order_id = fields.Many2one('pos.order', string='POS Order', ondelete='set null', index='btree_not_null')
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', ondelete='set null', index='btree_not_null')
    event_type = fields.Char(required=True)
    employee_id = fields.Many2one('hr.employee', string='Participant', ondelete='restrict', index=True, check_company=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', index='btree_not_null')
    role_id = fields.Many2one('incentive.attribution.role', string='Role', ondelete='restrict')
    share_percent = fields.Float(string='Share (%)', digits=(16, 4))
    source_currency_id = fields.Many2one('res.currency', string='Source Currency')
    source_base = fields.Monetary(
        currency_field='source_currency_id', help="The part of the line this participant is credited, in the sale's currency.")

    _credit_key_uniq = models.Constraint('UNIQUE(credit_key)', 'This participant is already credited for this line.')
    _company_period_idx = models.Index('(company_id, period_id)')

    def write(self, vals):
        """Refuse any edit: a credit is the snapshot the earnings were built on.

        Requirements: BR-SAP-0001
        """
        raise IncentiveRefusal(self.env._('A credit cannot be edited.'), 'ledger_immutable')

    def unlink(self):
        """Refuse to delete a credit: the history of who was credited is kept.

        Requirements: FR-SAP-0040
        """
        raise IncentiveRefusal(self.env._('Credits cannot be deleted.'), 'ledger_unlink')

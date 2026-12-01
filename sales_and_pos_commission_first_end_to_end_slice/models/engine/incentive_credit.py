from odoo import fields, models


class IncentiveCredit(models.Model):
    """The share of a sale credited to one participant (minimal shell built for EMPTY-27, completed by EMPTY-34).

    Requirements: FR-SAP-0040
    """
    _name = 'incentive.credit'
    _description = 'Incentive Credit'

    credit_key = fields.Char(index=True, copy=False, readonly=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)

from odoo import fields, models


class IncentiveEarning(models.Model):
    """One earning of the append-only ledger (minimal shell built for EMPTY-27, completed by EMPTY-34).

    Requirements: FR-SAP-0040
    """
    _name = 'incentive.earning'
    _description = 'Incentive Earning'

    earning_key = fields.Char(index=True, copy=False, readonly=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)

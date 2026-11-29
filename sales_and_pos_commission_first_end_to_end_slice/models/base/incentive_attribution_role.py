from odoo import fields, models


class IncentiveAttributionRole(models.Model):
    """Fixed catalog of credit roles a plan may allow, shipped as data."""
    _name = 'incentive.attribution.role'
    _description = 'Incentive Attribution Role'
    _order = 'sequence, id'

    code = fields.Char(required=True, readonly=True)
    name = fields.Char(required=True, translate=True, readonly=True)
    sequence = fields.Integer(default=10, readonly=True)

    _code_uniq = models.Constraint('unique(code)', 'The role code must be unique.')

from odoo import fields, models


class IncentiveReasonCode(models.Model):
    """Fixed catalog of adjustment reasons, shipped as data."""
    _name = 'incentive.reason.code'
    _description = 'Incentive Reason Code'
    _order = 'code'

    code = fields.Char(required=True, readonly=True)
    name = fields.Char(required=True, translate=True, readonly=True)
    is_automatic = fields.Boolean(string='Automatic', readonly=True, help="Set by the system, never chosen by a person.")
    finance_only = fields.Boolean(string='Finance Only', readonly=True, help="Only a finance/HR reviewer may approve adjustments with this reason.")

    _code_uniq = models.Constraint('unique(code)', 'The reason code must be unique.')

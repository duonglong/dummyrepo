from odoo import fields, models


class IncentiveHold(models.Model):
    """A reason an earning waits, open until it is cleared, excluded or waived.

    Requirements: FR-SAP-0040
    """
    _name = 'incentive.hold'
    _description = 'Incentive Hold'
    _order = 'id desc'
    _check_company_auto = True

    earning_id = fields.Many2one(
        'incentive.earning', string='Earning', required=True, ondelete='restrict', index=True, check_company=True)
    company_id = fields.Many2one(related='earning_id.company_id', store=True, index=True)
    employee_id = fields.Many2one(related='earning_id.employee_id', store=True, index=True)
    reason = fields.Char(required=True, help="Why the earning waits.")
    flag = fields.Char(help="The check that raised the hold.")
    state = fields.Selection(
        [('open', 'Open'), ('cleared', 'Cleared'), ('excluded', 'Excluded'), ('waived', 'Waived')],
        required=True, default='open', index=True, copy=False)
    released_by = fields.Many2one('res.users', string='Released By', readonly=True, copy=False, ondelete='set null')
    released_on = fields.Datetime(readonly=True, copy=False)

from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import FrozenTermsGuard


class IncentivePlanPrecedence(FrozenTermsGuard, models.Model):
    """One step of a version's credit order; the first source that yields an employee wins.

    Requirements: FR-SAP-0009
    """
    _name = 'incentive.plan.precedence'
    _description = 'Incentive Plan Precedence Step'
    _order = 'version_id, sequence, id'

    version_id = fields.Many2one('incentive.plan.version', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(required=True, default=10)
    source = fields.Selection([
        ('explicit', 'Explicit participants'),
        ('salesperson', 'Salesperson'),
        ('cashier', 'POS cashier'),
        ('store_default', 'Store default employee'),
    ], required=True, help="Where to look for the employee who gets the credit.")

    _version_source_uniq = models.Constraint(
        'UNIQUE(version_id, source)', 'A source can appear only once in the credit order of a version.')

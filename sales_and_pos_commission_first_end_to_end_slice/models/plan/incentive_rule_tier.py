from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import FrozenTermsGuard


class IncentiveRuleTier(FrozenTermsGuard, models.Model):
    """One attainment band of a tiered rule with its rate.

    Requirements: FR-SAP-0010
    """
    _name = 'incentive.rule.tier'
    _description = 'Incentive Rule Tier'
    _order = 'rule_id, from_percent, id'
    _terms_version_path = 'rule_id.version_id'

    rule_id = fields.Many2one('incentive.rule', required=True, ondelete='cascade', index=True)
    from_percent = fields.Float(required=True, help="Attainment, in percent of target, where this band starts.")
    to_percent = fields.Float(help="Attainment, in percent of target, where this band ends. Leave 0 for no upper bound.")
    rate_percent = fields.Float(required=True, digits=(16, 4), help="Rate paid inside this band, in percent.")

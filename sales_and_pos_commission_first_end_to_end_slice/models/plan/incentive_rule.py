from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import FrozenTermsGuard


class IncentiveRule(FrozenTermsGuard, models.Model):
    """One earning rule of a version, evaluated in ascending priority then id.

    Requirements: FR-SAP-0010, FR-SAP-0016
    """
    _name = 'incentive.rule'
    _description = 'Incentive Rule'
    _order = 'version_id, priority, id'

    version_id = fields.Many2one('incentive.plan.version', required=True, ondelete='cascade', index=True)
    name = fields.Char(required=True)
    priority = fields.Integer(required=True, default=10, help="Rules are evaluated from the lowest number up.")
    stacking_group = fields.Char(help="Rules with the same group do not add up; leave empty for rules that stack.")
    date_from = fields.Date(help="First day the rule applies. Leave empty for the version's start.")
    date_to = fields.Date(help="Last day the rule applies. Leave empty for the version's end.")
    currency_id = fields.Many2one('res.currency', related='version_id.currency_id', store=True)
    rule_type = fields.Selection([
        ('flat', 'Flat commission'),
        ('tiered', 'Tiered commission'),
        ('accelerator', 'Accelerator'),
        ('fixed_bonus', 'Fixed bonus'),
        ('spiff', 'Per-unit spiff'),
        ('margin', 'Margin-based reward'),
        ('team_pool', 'Team pool'),
        ('manager_override', 'Manager override'),
    ], required=True)
    amount_mode = fields.Selection([('percent', 'Percent'), ('fixed', 'Fixed amount')], required=True, default='percent')
    rate_percent = fields.Float(digits=(16, 4), help="Rate in percent when the amount is a percent.")
    fixed_amount = fields.Monetary(help="Amount when the amount is fixed, or the bonus or spiff amount.")
    milestone_percent = fields.Float(help="Attainment, in percent of target, from which an accelerator or bonus applies.")
    margin_floor_percent = fields.Float(help="Margin in percent below which a margin-based reward pays nothing.")
    rule_cap_amount = fields.Monetary(help="The most this rule pays. 0 means no cap.")
    pool_weight_basis = fields.Selection([
        ('role_weight', 'Role weight'),
        ('hours', 'Hours worked'),
        ('time_in_role', 'Time in role'),
        ('manager_contribution', 'Manager-confirmed contribution'),
    ], help="How a team pool is shared.")
    override_basis = fields.Selection([
        ('report_earnings', "Direct reports' earnings"),
        ('team_attainment', 'Team attainment'),
    ], help="What a manager override is based on.")
    tier_ids = fields.One2many('incentive.rule.tier', 'rule_id', string='Tiers', copy=True)
    condition_ids = fields.One2many('incentive.rule.condition', 'rule_id', string='Conditions', copy=False)
    condition_count = fields.Integer(compute='_compute_condition_count')

    @api.depends('condition_ids')
    def _compute_condition_count(self):
        for rule in self:
            rule.condition_count = len(rule.condition_ids)

    def copy(self, default=None):
        """Copy a rule with its tiers and its condition tree.

        Requirements: FR-SAP-0010, FR-SAP-0016
        """
        copy = super().copy(default)
        # parents first, so each copied node can point to the copy of its parent
        copies = {}
        for node in self.condition_ids.sorted(lambda condition: (condition.depth, condition.id)):
            values = node.copy_data({'rule_id': copy.id, 'parent_id': copies.get(node.parent_id.id, False)})[0]
            copies[node.id] = self.env['incentive.rule.condition'].create(values).id
        return copy

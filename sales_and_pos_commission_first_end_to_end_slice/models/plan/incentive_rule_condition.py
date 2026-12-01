from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import (
    FrozenTermsGuard, drop_empty_many2many)

MAX_CONDITION_DEPTH = 3
MAX_CONDITIONS_PER_RULE = 30


class IncentiveRuleCondition(FrozenTermsGuard, models.Model):
    """A node of a rule's condition tree: an ALL or ANY group, or a test on one dimension of the sale.

    Requirements: FR-SAP-0016
    """
    _name = 'incentive.rule.condition'
    _description = 'Incentive Rule Condition'
    _order = 'rule_id, sequence, id'
    _parent_name = 'parent_id'
    _terms_version_path = 'rule_id.version_id'

    rule_id = fields.Many2one('incentive.rule', required=True, ondelete='cascade', index=True)
    parent_id = fields.Many2one(
        'incentive.rule.condition', string='Group', ondelete='cascade', index=True,
        domain="[('rule_id', '=', rule_id), ('node_type', '=', 'group')]")
    sequence = fields.Integer(default=10)
    node_type = fields.Selection([('group', 'Group'), ('leaf', 'Test')], required=True, default='leaf')
    logic = fields.Selection(
        [('all', 'All must match'), ('any', 'Any may match')], default='all', help="How the nodes of a group combine.")
    negate = fields.Boolean(string='Exclude', help="Turn the node around: it matches when its test does not.")
    depth = fields.Integer(compute='_compute_depth', store=True, recursive=True)
    dimension = fields.Selection([
        ('channel', 'Channel'),
        ('pos_config', 'POS configuration'),
        ('team', 'Sales team'),
        ('role', 'Employee role'),
        ('product', 'Product'),
        ('category', 'Product category'),
        ('product_tag', 'Product tag'),
        ('partner', 'Customer'),
        ('partner_tag', 'Customer tag'),
        ('pricelist', 'Pricelist'),
        ('order_type', 'Order type'),
        ('payment_state', 'Payment state'),
        ('net_sales', 'Net sales'),
        ('quantity', 'Quantity'),
        ('margin', 'Margin'),
        ('discount', 'Discount'),
        ('invoice_status', 'Invoice status'),
        ('return_status', 'Return status'),
    ])
    operator = fields.Selection([
        ('in', 'is one of'), ('not_in', 'is none of'), ('gte', 'at least'), ('lte', 'at most'), ('eq', 'equals'),
    ])
    value_number = fields.Float()
    value_key = fields.Char(help="The value for tests on a choice, such as the channel or the payment state.")
    product_ids = fields.Many2many('product.product', string='Products')
    product_categ_ids = fields.Many2many('product.category', string='Product Categories')
    product_tag_ids = fields.Many2many('product.tag', string='Product Tags')
    partner_ids = fields.Many2many('res.partner', string='Customers')
    partner_category_ids = fields.Many2many('res.partner.category', string='Customer Tags')
    pos_config_ids = fields.Many2many('pos.config', string='Stores')
    team_ids = fields.Many2many('crm.team', string='Sales Teams')
    pricelist_ids = fields.Many2many('product.pricelist', string='Pricelists')
    role_ids = fields.Many2many('incentive.attribution.role', string='Roles')

    def copy_data(self, default=None):
        """Copy values without the empty many2many links, so copying needs no right on their models."""
        return drop_empty_many2many(self, super().copy_data(default))

    @api.depends('parent_id.depth')
    def _compute_depth(self):
        for node in self:
            node.depth = node.parent_id.depth + 1 if node.parent_id else 1

    @api.constrains('parent_id', 'rule_id', 'node_type', 'dimension', 'operator', 'logic')
    def _check_tree(self):
        """Refuse a tree deeper than 3 levels, a leaf with children or a node without its test.

        Requirements: FR-SAP-0016
        """
        if self._has_cycle('parent_id'):
            raise ValidationError(self.env._("A group cannot sit inside itself."))
        for node in self:
            if node.parent_id and (node.parent_id.rule_id != node.rule_id or node.parent_id.node_type != 'group'):
                raise ValidationError(self.env._("A condition can only sit inside a group of the same rule."))
            if node.node_type == 'group' and not node.logic:
                raise ValidationError(self.env._("Choose whether all or any of the group's conditions must match."))
            if node.node_type == 'leaf' and not (node.dimension and node.operator):
                raise ValidationError(self.env._("A condition needs what to test and how."))
            self._check_subtree(node)

    def _check_subtree(self, node) -> None:
        """Check the node and everything below it: same rule, groups only as parents, at most 3 levels."""
        for below in self.search([('id', 'child_of', node.id)]):
            level, ancestor = 1, below.parent_id
            while ancestor:
                level, ancestor = level + 1, ancestor.parent_id
            if below != node and (below.rule_id != node.rule_id or node.node_type != 'group'):
                raise ValidationError(self.env._("A condition can only sit inside a group of the same rule."))
            if level > MAX_CONDITION_DEPTH:
                raise ValidationError(self.env._(
                    "Conditions can be nested at most %(limit)s levels deep.", limit=MAX_CONDITION_DEPTH))

    @api.constrains('rule_id')
    def _check_condition_count(self):
        """Refuse a rule with more than 30 conditions.

        Requirements: FR-SAP-0016
        """
        for rule in self.rule_id:
            if self.search_count([('rule_id', '=', rule.id)]) > MAX_CONDITIONS_PER_RULE:
                raise ValidationError(self.env._(
                    "A rule can have at most %(limit)s conditions.", limit=MAX_CONDITIONS_PER_RULE))

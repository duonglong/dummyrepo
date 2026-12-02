from decimal import Decimal

from odoo import Command, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import CalcError
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc import amounts, conditions
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc.money import round_half_up, to_decimal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc.types import (
    CondNode, LineCtx, RuleTerms)
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.safety import condition_values

# the condition dimensions a sample line can answer, and how the calculation names them
SAMPLE_DIMENSIONS = {'channel': 'channel', 'category': 'category', 'net_sales': 'net_sales', 'quantity': 'quantity'}
SAMPLE_NUMBER_DIMENSIONS = ('net_sales', 'quantity')


class IncentiveSimulatorWizard(models.TransientModel):
    """Tests a plan version on sample sales: which rules match, which are skipped and why, and the amounts.

    Requirements: FR-SAP-0018
    """
    _name = 'incentive.simulator.wizard'
    _description = 'Incentive Rule Simulator'

    version_id = fields.Many2one('incentive.plan.version', required=True, ondelete='cascade')
    currency_id = fields.Many2one('res.currency', related='version_id.currency_id')
    line_ids = fields.One2many('incentive.simulator.line', 'wizard_id', string='Sample Lines')

    def action_simulate(self):
        """Fill the result of every sample line with the real calculation; nothing is stored beyond the wizard.

        Requirements: FR-SAP-0018

        The version, the picked orders and the rules are read with the rights of the caller.
        """
        self.ensure_one()
        self.version_id.check_access('read')
        rules = self.version_id.rule_ids.sorted(lambda rule: (rule.priority, rule.id))
        spent = {'rule': {}, 'person': {}, 'plan': Decimal('0')}
        for line in self.line_ids:
            line._simulate(rules, spent)
        return {
            'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
            'view_mode': 'form', 'target': 'new'}


class IncentiveSimulatorLine(models.TransientModel):
    """One sample sale of the simulator, typed in or picked from an existing order, with its result.

    Requirements: FR-SAP-0018
    """
    _name = 'incentive.simulator.line'
    _description = 'Incentive Simulator Sample Line'

    wizard_id = fields.Many2one('incentive.simulator.wizard', required=True, ondelete='cascade')
    currency_id = fields.Many2one('res.currency', related='wizard_id.currency_id')
    pos_order_id = fields.Many2one('pos.order', string='POS Order')
    sale_order_id = fields.Many2one('sale.order', string='Sales Order')
    channel = fields.Selection([('pos', 'POS'), ('sale', 'Sales')], default='pos', required=True)
    category_id = fields.Many2one('product.category', string='Product Category')
    quantity = fields.Float(default=1.0)
    base_amount = fields.Monetary(string='Net Sales')
    cost_amount = fields.Monetary(string='Cost')
    employee_id = fields.Many2one('hr.employee', string='Employee')
    attainment_percent = fields.Float(
        default=100.0, help="Attainment, in percent of target, used by tiered rules and accelerators.")
    matched_rule_ids = fields.Many2many('incentive.rule', string='Matched Rules', readonly=True)
    skipped_text = fields.Text(string='Skipped Rules', readonly=True)
    attribution_text = fields.Char(string='Attribution', readonly=True)
    amount = fields.Monetary(readonly=True)
    detail_text = fields.Text(string='Calculation', readonly=True)

    @api.onchange('pos_order_id', 'sale_order_id')
    def _onchange_order(self):
        """Copy the figures of the picked order into the line."""
        if self.pos_order_id or self.sale_order_id:
            for name, value in self._order_figures().items():
                self[name] = value

    @api.constrains('pos_order_id', 'sale_order_id')
    def _check_one_order(self):
        """Refuse a line that names both a POS order and a sales order."""
        if self.filtered(lambda line: line.pos_order_id and line.sale_order_id):
            raise ValidationError(self.env._("Pick a POS order or a sales order, not both."))

    def _order_samples(self) -> list:
        """One (employee, LineCtx) per line of the picked order, in the plan's currency, as the engine judges them.

        Requirements: FR-SAP-0018, BR-SAP-0002, BR-SAP-0005

        The order is read with the rights of the caller and must belong to the plan's company.
        """
        order = self.pos_order_id or self.sale_order_id
        if not order:
            return []
        order.check_access('read')
        version = self.wizard_id.version_id
        if order.company_id != version.company_id:
            raise ValidationError(self.env._("%(order)s belongs to another company than the plan.", order=order.display_name))
        day = fields.Date.to_date(order.date_order)

        def converted(value):
            return to_decimal(order.currency_id._convert(value, version.currency_id, version.company_id, day))

        if self.pos_order_id:
            channel, employee = 'pos', order.employee_id
            figures = [(line.product_id, line.qty, line.price_subtotal, line.total_cost) for line in order.lines]
        else:
            channel, employee = 'sale', order.user_id.employee_id
            figures = [
                (line.product_id, line.product_uom_qty, line.price_subtotal, line.purchase_price * line.product_uom_qty)
                for line in order.order_line.filtered(lambda line: not line.display_type)]
        return [(employee, LineCtx(
            channel=channel, category=product.categ_id.name or '', net_sales=converted(net), cost=converted(cost),
            quantity=to_decimal(quantity))) for product, quantity, net, cost in figures]

    def _order_figures(self) -> dict:
        """The picked order's totals for the line's fields, in the plan's currency; the judging uses its lines."""
        samples = self._order_samples()
        if not samples:
            return {}
        return {
            'channel': samples[0][1].channel, 'employee_id': samples[0][0].id, 'category_id': False,
            'quantity': float(sum(ctx.quantity for _, ctx in samples)),
            'base_amount': float(sum(ctx.net_sales for _, ctx in samples)),
            'cost_amount': float(sum(ctx.cost for _, ctx in samples))}

    def _context(self) -> LineCtx:
        return LineCtx(
            channel=self.channel, category=self.category_id.name or '', net_sales=to_decimal(self.base_amount),
            cost=to_decimal(self.cost_amount), quantity=to_decimal(self.quantity))

    def _simulate(self, rules, spent: dict) -> None:
        """Evaluate each rule on every sale line behind this sample and store the matches, skip reasons and amount.

        Requirements: FR-SAP-0018, FR-SAP-0016, FR-SAP-0015, BR-SAP-0005

        Reads only; the only record written is this transient line. ``spent`` carries what earlier sample lines
        of the wizard already used of each rule cap, each person's cap and the plan budget.
        """
        samples = self._order_samples()
        if samples:
            self.write(self._order_figures())  # the figures of a picked order are read-only on screen
        else:
            samples = [(self.employee_id, self._context())]
        rounding = to_decimal(self.currency_id.rounding or 0.01)
        matched, reasons, details, total = self.env['incentive.rule'], {}, [], Decimal('0')
        for employee, ctx in samples:
            paid_groups = {}
            for rule in rules:
                reason, amount, detail = self._judge(rule, ctx, paid_groups, employee, spent, rounding)
                if reason:
                    reasons.setdefault(rule, reason)
                    continue
                matched |= rule
                total += amount
                details.append(detail)
        skipped = ['%s: %s' % (rule.name, reason) for rule, reason in reasons.items() if rule not in matched]
        self.write({
            'matched_rule_ids': [Command.set(matched.ids)], 'skipped_text': '\n'.join(skipped),
            'detail_text': '\n'.join(details), 'amount': float(total),
            'attribution_text': self._attribution()})

    def _attribution(self) -> str:
        """Who is credited: the sample line's employee gets the whole sale; empty when no employee is given."""
        return self.env._("%(employee)s 100%%", employee=self.employee_id.name) if self.employee_id else ''

    def _judge(self, rule, ctx: LineCtx, paid_groups: dict, employee, spent: dict, rounding: Decimal) -> tuple:
        """Return (skip reason, rounded payable amount, detail line) for one rule on one sale line.

        The reason is empty when the rule matches and pays; the amount is limited by the rule cap, the person's
        cap and the plan budget exactly as the calculation limits it.

        Requirements: FR-SAP-0018, FR-SAP-0015
        """
        root = self._condition_tree(rule)
        if root is None:
            return self.env._("a condition cannot be tested on a sample line"), None, None
        result = conditions.evaluate(root, ctx)
        if not result.matched:
            return result.reason, None, None
        if rule.stacking_group and rule.stacking_group in paid_groups:
            return self.env._("stacking group %(group)s already paid by %(rule)s",
                              group=rule.stacking_group, rule=paid_groups[rule.stacking_group]), None, None
        try:
            amount = amounts.rule_amount(self._terms(rule), ctx, to_decimal(self.attainment_percent))
        except CalcError as error:
            return str(error), None, None
        version = self.wizard_id.version_id
        person_limits = [to_decimal(limit) for limit in (version.cap_amount, version.individual_max_amount) if limit]
        payable, capped = amounts.apply_caps(
            amount.amount, spent['rule'].get(rule.id, Decimal('0')),
            to_decimal(rule.rule_cap_amount) if rule.rule_cap_amount else None,
            to_decimal(version.budget_amount) - spent['plan'] if version.budget_amount else None,
            min(person_limits) - spent['person'].get(employee.id, Decimal('0')) if person_limits else None)
        payable = round_half_up(payable, rounding)
        spent['rule'][rule.id] = spent['rule'].get(rule.id, Decimal('0')) + payable
        spent['person'][employee.id] = spent['person'].get(employee.id, Decimal('0')) + payable
        spent['plan'] += payable
        if rule.stacking_group:
            paid_groups[rule.stacking_group] = rule.name
        detail = '%s: %s = %s' % (rule.name, amount.formula, amount.amount)
        if capped:
            detail += self.env._(" (capped to %(payable)s)", payable=payable)
        return '', payable, detail

    @staticmethod
    def _terms(rule) -> RuleTerms:
        rule_type = 'fixed_bonus' if rule.amount_mode == 'fixed' and rule.rule_type == 'flat' else rule.rule_type
        return RuleTerms(
            rule_type=rule_type, rate_percent=to_decimal(rule.rate_percent), fixed_amount=to_decimal(rule.fixed_amount),
            milestone_percent=to_decimal(rule.milestone_percent),
            margin_floor_percent=to_decimal(rule.margin_floor_percent),
            tiers=tuple((to_decimal(tier.from_percent), to_decimal(tier.to_percent) if tier.to_percent else None,
                         to_decimal(tier.rate_percent)) for tier in rule.tier_ids.sorted('from_percent')))

    def _condition_tree(self, rule):
        """The rule's conditions as one ALL group for the calculation, or None when a test is beyond a sample line."""
        by_parent = {}
        for node in rule.condition_ids.sorted(lambda n: (n.sequence, n.id)):
            by_parent.setdefault(node.parent_id.id, []).append(node)

        def build(node):
            if node.node_type == 'group':
                children = tuple(build(child) for child in by_parent.get(node.id, []))
                return None if None in children else CondNode(
                    node_type='group', logic=node.logic, children=children, negate=node.negate)
            if node.dimension not in SAMPLE_DIMENSIONS:
                return None
            return CondNode(
                node_type='leaf', dimension=SAMPLE_DIMENSIONS[node.dimension], operator=node.operator,
                values=self._values(node), negate=node.negate)

        children = tuple(build(node) for node in by_parent.get(False, []))
        return None if None in children else CondNode(node_type='group', logic='all', children=children)

    @staticmethod
    def _values(node) -> tuple:
        if node.dimension == 'category':
            return tuple(node.product_categ_ids.mapped('name'))
        values = condition_values(node)
        if node.dimension in SAMPLE_NUMBER_DIMENSIONS:
            return tuple(to_decimal(value) for value in values)
        return tuple(values)

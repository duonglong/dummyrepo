from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import FROZEN_STATES

# plan settings that change what an approved version pays
PLAN_TERM_FIELDS = ('company_id', 'currency_id', 'channel', 'calculation_frequency', 'settlement_frequency')


class IncentivePlan(models.Model):
    """Header of an incentive plan: owner, company, currency, channel and frequencies.

    Requirements: FR-SAP-0009
    """
    _name = 'incentive.plan'
    _description = 'Incentive Plan'
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company,
        help="The company whose sales and staff this plan covers.")
    owner_id = fields.Many2one(
        'res.users', string='Owner', required=True, ondelete='restrict', default=lambda self: self.env.user,
        help="The person accountable for the plan. Must work in the plan's company.")
    template_kind = fields.Selection([
        ('cashier', 'Cashier'),
        ('store_staff', 'Store staff'),
        ('sales_rep', 'Sales representative'),
        ('account_manager', 'Account manager'),
        ('team_leader', 'Team leader'),
        ('store_manager', 'Store manager'),
        ('custom', 'Custom'),
    ], string='Template', required=True, default='custom', copy=False,
        help="A new plan starts from the first version of this template. Custom starts empty.")
    is_template = fields.Boolean(copy=False, readonly=True)
    channel = fields.Selection(
        [('pos', 'POS'), ('sale', 'Sales'), ('both', 'POS and Sales')],
        required=True, compute='_compute_channel', store=True, readonly=False, precompute=True,
        help="The sales channel whose transactions this plan pays on.")
    currency_id = fields.Many2one(
        'res.currency', required=True, ondelete='restrict',
        compute='_compute_currency_id', store=True, readonly=False, precompute=True,
        help="The currency of every amount in the plan's versions.")
    calculation_frequency = fields.Selection(
        [('daily', 'Daily'), ('weekly', 'Weekly'), ('monthly', 'Monthly')],
        required=True, default='daily', help="How often earnings are calculated.")
    settlement_frequency = fields.Selection(
        [('monthly', 'Monthly'), ('quarterly', 'Quarterly')],
        required=True, default='monthly', help="How often earnings are settled in a statement.")
    version_ids = fields.One2many('incentive.plan.version', 'plan_id', string='Versions')
    active_version_id = fields.Many2one(
        'incentive.plan.version', string='Active Version', compute='_compute_active_version_id', store=True)
    pool_member_ids = fields.One2many('incentive.pool.member', 'plan_id', string='Pool Members')
    rule_ids = fields.One2many('incentive.rule', compute='_compute_rule_ids', string='Rules')
    rule_count = fields.Integer(compute='_compute_rule_ids')

    @api.depends('template_kind')
    def _compute_channel(self):
        for plan in self:
            plan.channel = plan._template_plan().channel or plan.channel or 'both'

    @api.depends('company_id')
    def _compute_currency_id(self):
        for plan in self:
            plan.currency_id = plan.company_id.currency_id

    @api.depends('version_ids.state', 'version_ids.date_start')
    def _compute_active_version_id(self):
        for plan in self:
            active = plan.version_ids.filtered(lambda version: version.state == 'active')
            plan.active_version_id = active.sorted(lambda version: (version.date_start, version.id))[-1:]

    @api.depends('version_ids.rule_ids')
    def _compute_rule_ids(self):
        for plan in self:
            plan.rule_ids = plan.version_ids.rule_ids
            plan.rule_count = len(plan.rule_ids)

    @api.constrains('company_id', 'owner_id')
    def _check_owner_company(self):
        """Refuse an owner who does not work in the plan's company.

        Requirements: FR-SAP-0009
        """
        for plan in self:
            if plan.company_id not in plan.owner_id.company_ids:
                raise ValidationError(self.env._(
                    "%(owner)s does not work in %(company)s and cannot own this plan.",
                    owner=plan.owner_id.name, company=plan.company_id.name))

    def _template_plan(self) -> "incentive.plan":
        """Return the template plan of this plan's template kind, or nothing for a custom plan."""
        if self.template_kind == 'custom':
            return self.browse()
        # sudo: the template belongs to the module's data, in the main company, and a plan
        # administrator of another company must still be able to read it; the read is the only use.
        return self.sudo().with_context(active_test=False).search([
            ('is_template', '=', True), ('template_kind', '=', self.template_kind)], limit=1)

    def _create_template_version(self) -> None:
        """Create this plan's first draft version from its template's version."""
        source = self._template_plan().version_ids[:1]
        if not source:
            return
        values = source.copy_data({'plan_id': self.id, 'date_start': fields.Date.context_today(self)})[0]
        self.env['incentive.plan.version'].create(values)

    @api.model_create_multi
    def create(self, vals_list):
        """Create plans; a plan made from a template gets the template's first version.

        Requirements: FR-SAP-0009
        """
        plans = super().create(vals_list)
        for plan in plans.filtered(lambda p: p.template_kind != 'custom' and not p.is_template and not p.version_ids):
            plan._create_template_version()
        return plans

    def write(self, vals):
        """Refuse a change of company, currency, channel or frequencies once a version is approved.

        Requirements: FR-SAP-0010, BR-SAP-0007
        """
        frozen = self.filtered(lambda plan: plan.version_ids.filtered(lambda version: version.state in FROZEN_STATES))
        before = {plan.id: plan._term_values() for plan in frozen}
        result = super().write(vals)
        # compared after the write: a stored compute (channel from the template, currency from the company)
        # can change a term without the key being in vals
        if any(plan._term_values() != before[plan.id] for plan in frozen):
            raise IncentiveRefusal(
                self.env._("A plan with approved versions cannot change this way. Create a new version instead."),
                'version_immutable')
        return result

    def _term_values(self) -> tuple:
        self.ensure_one()
        return tuple(self[name] for name in PLAN_TERM_FIELDS)

    def unlink(self):
        """Delete plans whose versions are all still drafts or in testing; refuse the rest.

        Requirements: BR-SAP-0007
        """
        self._ensure_no_frozen_version()
        self.version_ids.unlink()
        return super().unlink()

    def _ensure_no_frozen_version(self) -> None:
        if self.version_ids.filtered(lambda version: version.state in FROZEN_STATES):
            raise IncentiveRefusal(
                self.env._("A plan with approved versions cannot change this way. Create a new version instead."),
                'version_immutable')

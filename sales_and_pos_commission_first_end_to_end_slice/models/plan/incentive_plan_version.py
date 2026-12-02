from odoo import SUPERUSER_ID, Command, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan import lifecycle

# set only by the lifecycle service, never by a plain write
LIFECYCLE_FIELDS = ('state', 'approver_id', 'approved_at', 'is_retroactive', 'terms_editor_ids')
# results computed after the terms were set; they may be stored while the version is still open for review
RESULT_FIELDS = (
    'preview_participant_count', 'preview_cost', 'preview_previous_cost', 'preview_difference', 'safety_findings')


class IncentivePlanVersion(models.Model):
    """One dated version of a plan's terms, with its lifecycle and approval.

    Requirements: FR-SAP-0009, FR-SAP-0010, FR-SAP-0011, FR-SAP-068, BR-SAP-0007
    """
    _name = 'incentive.plan.version'
    _description = 'Incentive Plan Version'
    _order = 'plan_id, number desc, id desc'

    # Lifecycle
    plan_id = fields.Many2one('incentive.plan', required=True, ondelete='restrict', index=True)
    number = fields.Integer(required=True, copy=False, help="Version number inside the plan.")
    state = fields.Selection([
        ('draft', 'Draft'),
        ('testing', 'Testing'),
        ('approved', 'Approved'),
        ('scheduled', 'Scheduled'),
        ('active', 'Active'),
        ('suspended', 'Suspended'),
        ('expired', 'Expired'),
        ('archived', 'Archived'),
    ], required=True, default='draft', copy=False, readonly=True, index=True)
    date_start = fields.Date(required=True, help="First day the version's terms apply.")
    date_end = fields.Date(help="Last day the version's terms apply. Leave empty for no end.")
    author_id = fields.Many2one(
        'res.users', string='Author', required=True, copy=False, ondelete='restrict', readonly=True,
        default=lambda self: self.env.user)
    approver_id = fields.Many2one('res.users', string='Approver', copy=False, readonly=True, ondelete='restrict')
    approved_at = fields.Datetime(copy=False, readonly=True)
    is_retroactive = fields.Boolean(
        copy=False, readonly=True,
        help="Set at approval when the version starts before that day on a plan that already has an active version.")
    terms_editor_ids = fields.Many2many(
        'res.users', 'incentive_plan_version_terms_editor_rel', 'version_id', 'user_id', string='Editors of the Terms',
        copy=False, readonly=True,
        help="The people who changed the terms of this version. They cannot approve it.")
    is_terms_editor = fields.Boolean(
        compute='_compute_is_terms_editor',
        help="Set when you authored this version or changed its terms: you cannot approve it.")
    previous_version_id = fields.Many2one(
        'incentive.plan.version', string='Copied From', copy=False, readonly=True, ondelete='restrict')
    company_id = fields.Many2one('res.company', related='plan_id.company_id', store=True, index=True)
    currency_id = fields.Many2one('res.currency', related='plan_id.currency_id', store=True)

    # Scope
    role_ids = fields.Many2many(
        'incentive.attribution.role', 'incentive_plan_version_role_rel', 'version_id', 'role_id', string='Roles',
        help="Attribution roles the plan covers. Empty means all.")
    employee_category_ids = fields.Many2many('hr.employee.category', string='Employee Groups')
    pos_config_ids = fields.Many2many(
        'pos.config', 'incentive_plan_version_pos_config_rel', 'version_id', 'pos_config_id', string='Stores')
    team_ids = fields.Many2many('crm.team', string='Sales Teams')
    product_ids = fields.Many2many(
        'product.product', 'incentive_plan_version_product_rel', 'version_id', 'product_id', string='Products')
    product_categ_ids = fields.Many2many('product.category', string='Product Categories')
    partner_ids = fields.Many2many(
        'res.partner', 'incentive_plan_version_partner_rel', 'version_id', 'partner_id', string='Customers')
    partner_category_ids = fields.Many2many(
        'res.partner.category', 'incentive_plan_version_partner_categ_rel', 'version_id', 'category_id',
        string='Customer Tags')

    # Counting
    calculation_frequency = fields.Selection(
        [('daily', 'Daily'), ('weekly', 'Weekly'), ('monthly', 'Monthly')],
        required=True, default='daily', help="How often earnings are calculated.")
    settlement_frequency = fields.Selection(
        [('monthly', 'Monthly'), ('quarterly', 'Quarterly')],
        required=True, default='monthly', help="How often earnings are settled in a statement.")
    milestone = fields.Selection([
        ('pos_paid', 'POS order paid'),
        ('so_confirmed', 'Sales order confirmed'),
        ('inv_posted', 'Invoice posted'),
        ('inv_paid', 'Invoice paid'),
        ('collected', 'Amount collected'),
    ], required=True, help="The event after which a sale counts for this plan.")
    basis = fields.Selection([
        ('order_amount', 'Order amount'),
        ('invoiced', 'Invoiced amount'),
        ('paid', 'Paid amount'),
        ('margin', 'Gross margin'),
        ('collected', 'Collected amount'),
    ], required=True, help="The amount the rules are applied to.")
    gross_or_net = fields.Selection(
        [('net', 'Net (without tax)'), ('gross', 'Gross (with tax)')], default='net', required=True)
    include_delivery = fields.Boolean()
    include_deposit = fields.Boolean()
    net_of_refunds = fields.Boolean(default=True)
    excluded_partner_category_ids = fields.Many2many(
        'res.partner.category', 'incentive_plan_version_excl_partner_categ_rel', 'version_id', 'category_id',
        string='Excluded Customer Tags', help="Sales to customers with these tags do not count, for example staff or samples.")
    excluded_product_ids = fields.Many2many(
        'product.product', 'incentive_plan_version_excl_product_rel', 'version_id', 'product_id',
        string='Excluded Products')
    excluded_pos_config_ids = fields.Many2many(
        'pos.config', 'incentive_plan_version_excl_pos_config_rel', 'version_id', 'pos_config_id',
        string='Excluded Stores')
    staged_release = fields.Boolean(help="Release the earning in steps as the customer pays.")
    proration = fields.Boolean(
        default=True, help="Prorate targets and eligibility by the assignment dates in calendar days. "
                           "A new version starts with it on; a copy keeps the choice of the version it copies.")

    # Attribution
    precedence_ids = fields.One2many('incentive.plan.precedence', 'version_id', string='Credit Order', copy=True)
    allowed_role_ids = fields.Many2many(
        'incentive.attribution.role', 'incentive_plan_version_allowed_role_rel', 'version_id', 'role_id',
        string='Split Roles', help="Roles that may share the credit of one sale.")
    split_cap_percent = fields.Float(
        default=100.0, help="The most credit, in percent of the sale, that may be given out in total.")
    line_level_split = fields.Boolean(help="Allow different people to share different lines of one order.")

    # Money limits
    threshold_percent = fields.Float(help="Attainment, in percent of target, below which nothing is earned. 0 means no threshold.")
    cap_amount = fields.Monetary(help="The most one person earns per period. 0 means no cap.")
    budget_amount = fields.Monetary(help="The most the plan may cost. 0 means no budget limit.")
    individual_max_amount = fields.Monetary(help="The most one person may earn in total. 0 means no limit.")
    guarantee_amount = fields.Monetary(help="Minimum amount advanced to each person. 0 means no guarantee.")
    guarantee_recoverable = fields.Boolean(help="Recover the guarantee from later earnings.")

    # Recovery
    recovery_method = fields.Selection([
        ('carry_forward', 'Carry forward'),
        ('future_offset', 'Offset against future earnings'),
        ('capped', 'Capped recovery'),
        ('write_off', 'Write off with approval'),
    ], required=True, help="How money is recovered when a sale is returned after it was paid.")
    recovery_cap_amount = fields.Monetary(help="The most recovered per period when the method is capped.")
    window_return_days = fields.Integer(help="Days after a sale during which a product return recovers the earning. 0 means no limit.")
    window_bad_debt_days = fields.Integer(help="Days during which bad debt recovers the earning. 0 means no limit.")
    window_fraud_days = fields.Integer(help="Days during which fraud recovers the earning. 0 means no limit.")
    window_cancel_days = fields.Integer(help="Days during which a customer cancellation recovers the earning. 0 means no limit.")
    carry_forward_policy = fields.Selection(
        [('carry_all', 'Carry all open amounts'), ('carry_negative_only', 'Carry negative balances only')],
        default='carry_all', required=True)
    dispute_window_days = fields.Integer(help="Days staff may dispute a statement line. 0 uses the company setting.")

    # Gates
    exception_discount_percent = fields.Float(help="Discount in percent above which a POS sale is flagged for review.")  # sdd-allow: money-float a percentage, not an amount
    high_value_void_amount = fields.Monetary(help="Voided POS amount above which the void is flagged. 0 means never.")
    max_discount_percent = fields.Float(help="Discount in percent above which a sale earns nothing. 0 means no gate.")  # sdd-allow: money-float a percentage, not an amount
    min_margin_percent = fields.Float(help="Margin in percent below which a sale earns nothing. 0 means no gate.")
    overdue_days = fields.Integer(help="Days an invoice may be overdue before earnings are held. 0 means no gate.")
    max_cash_difference = fields.Monetary(help="Largest till cash difference that still earns the store reward. 0 means no gate.")
    required_training_tag_id = fields.Many2one(
        'hr.employee.category', string='Required Training', ondelete='restrict',
        help="Employees without this tag earn no store or shift reward.")
    repeat_months = fields.Integer(help="Months a repeat-order commission keeps paying. 0 means no repeat commission.")
    repeat_rate_percent = fields.Float(help="Rate of the repeat-order commission, in percent.")
    forecast_quote_weight_percent = fields.Float(
        help="Share of open quotations counted in the forecast, in percent. 0 counts none.")

    # Impact preview
    preview_participant_count = fields.Integer(readonly=True)
    preview_cost = fields.Monetary(readonly=True)
    preview_previous_cost = fields.Monetary(readonly=True)
    preview_difference = fields.Monetary(readonly=True)
    safety_findings = fields.Text(readonly=True)

    rule_ids = fields.One2many('incentive.rule', 'version_id', string='Rules')
    rule_count = fields.Integer(compute='_compute_rule_count')

    _plan_number_uniq = models.Constraint('UNIQUE(plan_id, number)', 'Version numbers are unique inside a plan.')

    @api.depends('plan_id.name', 'number')
    def _compute_display_name(self):
        for version in self:
            version.display_name = '%s v%s' % (version.plan_id.name or '', version.number)

    @api.depends('rule_ids')
    def _compute_rule_count(self):
        for version in self:
            version.rule_count = len(version.rule_ids)

    @api.constrains('milestone')
    def _check_milestone(self):
        """Refuse a version without a counting milestone.

        Requirements: FR-SAP-0009
        """
        if self.filtered(lambda version: not version.milestone):
            raise ValidationError(self.env._("Choose when a sale counts (the counting milestone) before saving."))

    @api.constrains('split_cap_percent')
    def _check_split_cap(self):
        """Refuse a split cap outside 0 to 100 percent, 0 excluded.

        Requirements: FR-SAP-0009
        """
        if self.filtered(lambda version: not 0 < version.split_cap_percent <= 100):
            raise ValidationError(self.env._("The split cap must be above 0 and at most 100 percent."))

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        """Refuse an end date before the start date.

        Requirements: FR-SAP-0009
        """
        if self.filtered(lambda version: version.date_end and version.date_end < version.date_start):
            raise ValidationError(self.env._("A version cannot end before it starts."))

    @api.depends('author_id', 'terms_editor_ids')
    @api.depends_context('uid')
    def _compute_is_terms_editor(self):
        for version in self:
            version.is_terms_editor = self.env.user == version.author_id or self.env.user in version.terms_editor_ids

    @api.model_create_multi
    def create(self, vals_list):
        """Create draft versions, numbered after the plan's last one when no number is given.

        Requirements: FR-SAP-0009, FR-SAP-0010, FR-SAP-0011

        The person creating the version and its author are the first editors of the terms: the author is a value
        the caller can name, so the acting user is recorded too.
        """
        next_number = {}
        for vals in vals_list:
            if not vals.get('number') and vals.get('plan_id'):
                plan = self.env['incentive.plan'].browse(vals['plan_id'])
                last = next_number.get(plan.id, max(plan.version_ids.mapped('number'), default=0))
                next_number[plan.id] = vals['number'] = last + 1
        versions = super().create(vals_list)
        if versions.filtered(lambda v: v.state != 'draft' or v.approver_id or v.approved_at or v.is_retroactive):
            raise IncentiveRefusal(
                self.env._("A new version always starts as a draft; approval is given through the Approve button."),
                'invalid_transition')
        versions._add_terms_editors(self.env.user)
        for author in versions.author_id:
            versions.filtered(lambda v: v.author_id == author)._add_terms_editors(author)
        return versions

    def write(self, vals):
        """Refuse a direct change of state or approval, and any change of terms from approved onward.

        Requirements: FR-SAP-0010, FR-SAP-0011, FR-SAP-068, BR-SAP-0007

        A change of terms by a person is recorded, so the person cannot approve the version.
        """
        if any(name in vals for name in LIFECYCLE_FIELDS):
            raise IncentiveRefusal(
                self.env._("A version moves along its lifecycle through the buttons of its form."),
                'invalid_transition')
        if any(name not in RESULT_FIELDS for name in vals):
            lifecycle.ensure_terms_editable(self)
            result = super().write(vals)
            self._add_terms_editors(self.env.user)
            return result
        return super().write(vals)

    def unlink(self):
        """Delete draft or testing versions only.

        Requirements: FR-SAP-0010, BR-SAP-0007
        """
        lifecycle.ensure_terms_editable(self)
        return super().unlink()

    def copy(self, default=None):
        """Copy a version as the next draft of its plan, with its rules.

        Requirements: FR-SAP-0010

        The copy has the next number, the copier as author, no approval and points back
        to the version it came from.
        """
        self.ensure_one()
        default = dict(default or {})
        plan = self.env['incentive.plan'].browse(default.get('plan_id', self.plan_id.id))
        default.setdefault('number', max(plan.version_ids.mapped('number'), default=0) + 1)
        default.setdefault('previous_version_id', self.id)
        copy = super().copy(default)
        for rule in self.rule_ids:
            rule.copy({'version_id': copy.id, 'name': rule.name})
        return copy

    def copy_data(self, default=None):
        """Copy values without the empty many2many links, so copying needs no right on their models."""
        return lifecycle.drop_empty_many2many(self, super().copy_data(default))

    def _add_terms_editors(self, user) -> None:
        """Record ``user`` as an editor of the terms; nothing for the superuser (cron, install)."""
        if user.id == SUPERUSER_ID:
            return
        # sudo: a reviewer may change a tier or a pool member without the right to write the version;
        # the write adds the editor link only, after the guard of the caller passed.
        missing = self.sudo().filtered(lambda v: user not in v.terms_editor_ids)
        if missing:
            super(IncentivePlanVersion, missing).write({'terms_editor_ids': [Command.link(user.id)]})

    def _apply_state(self, vals: dict) -> None:
        """Write state, approval and flag values; only the lifecycle service calls this."""
        super().write(vals)

    def action_submit_testing(self):
        """Move draft versions to testing.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'testing')

    def action_return_to_draft(self):
        """Move versions in testing back to draft.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'draft')

    def action_approve(self):
        """Approve versions in testing: a second person only.

        Requirements: FR-SAP-0011
        """
        for version in self:
            lifecycle.approve(version)

    def action_schedule(self):
        """Schedule approved versions; they become active on their start date.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'scheduled')

    def action_suspend(self):
        """Suspend active versions.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'suspended')

    def action_resume(self):
        """Make suspended versions active again.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'active')

    def action_archive_version(self):
        """Archive versions that are no longer used.

        Requirements: FR-SAP-0010
        """
        for version in self:
            lifecycle.advance(version, 'archived')

    def action_new_version(self):
        """Copy the version as the next draft and open it.

        Requirements: FR-SAP-0010
        """
        self.ensure_one()
        return self.copy()._get_records_action()

    @api.model
    def _cron_activate(self):
        """Daily job: activate scheduled versions that start today or earlier and expire the ones that ended.

        Requirements: FR-SAP-0010
        """
        lifecycle.activate_due(self.env, fields.Date.context_today(self))

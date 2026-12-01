from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from datetime import timedelta

from .incentive_audit_event import main_app_defines

# Requirements: FR-SAP2-0026 - money fields are readable only by these groups.
MONEY_GROUPS = ','.join(
    'sales_and_pos_commission_first_end_to_end_slice.group_incentive_' + name
    for name in ('supervisor', 'sales_manager', 'admin', 'reviewer', 'detail_viewer'))

MEASURES = [
    ('net_sales', 'Net sales'),
    ('units', 'Units'),
    ('gross_margin', 'Gross margin'),
    ('new_customers', 'New customers'),
    ('service_attachments', 'Service attachments'),
    ('transactions', 'Transactions'),
]


class IncentiveRefusal(UserError):
    """A refusal of the incentive suite with a short code (for example ``in_use``)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


if not main_app_defines('incentive.region'):

    class IncentiveRegionStandIn(models.Model):
        """Stand-in of the main app's region until it is built."""
        _name = 'incentive.region'
        _description = 'Incentive region'

        name = fields.Char()


if not main_app_defines('incentive.attribution.role'):

    class IncentiveAttributionRoleStandIn(models.Model):
        """Stand-in of the main app's attribution role until it is built."""
        _name = 'incentive.attribution.role'
        _description = 'Incentive attribution role'

        name = fields.Char()


class IncentiveContest(models.Model):
    """Requirements: FR-SAP2-0001, FR-SAP2-0016, FR-SAP2-0023, FR-SAP2-0025, FR-SAP2-0026, NFR-SAP2-0002, NFR-SAP2-0005.

    A time-bound contest on top of the base plans: dates, scope, measure, prizes and budget.
    """
    _name = 'incentive.contest'
    _description = 'Incentive contest'
    _check_company_auto = True
    _order = 'date_start desc, id desc'

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company, ondelete='restrict', index=True)
    kind = fields.Selection(
        [('ranking', 'Ranking'), ('milestone', 'Milestone'), ('overlay', 'Overlay')], required=True)
    owner_id = fields.Many2one(
        'res.users', required=True, default=lambda self: self.env.user, ondelete='restrict',
        check_company=True)
    active = fields.Boolean(default=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('approved', 'Approved'),
        ('running', 'Running'),
        ('ended', 'Ended'),
        ('awarded', 'Awarded'),
        ('closed', 'Closed'),
        ('cancelled', 'Cancelled'),
    ], required=True, default='draft', copy=False, index=True)

    date_start = fields.Date(required=True)
    date_end = fields.Date(required=True)
    return_grace_days = fields.Integer(default=14)
    awards_open_date = fields.Date(compute='_compute_awards_open_date', store=True)

    pos_config_ids = fields.Many2many('pos.config', string='Stores', check_company=True)
    region_ids = fields.Many2many('incentive.region', string='Regions')
    team_ids = fields.Many2many('crm.team', string='Sales teams', check_company=True)
    role_ids = fields.Many2many('incentive.attribution.role', string='Roles')
    product_ids = fields.Many2many('product.product', string='Products', check_company=True)
    product_categ_ids = fields.Many2many('product.category', string='Product categories')
    employee_category_ids = fields.Many2many('hr.employee.category', string='Employee tags')

    measure = fields.Selection(MEASURES, required=True)
    secondary_measure = fields.Selection(MEASURES)
    tie_break = fields.Selection(
        [('earliest', 'Earliest to reach'), ('secondary', 'Secondary measure'), ('shared', 'Shared rank')],
        required=True, default='earliest')
    visibility = fields.Selection(
        [('personal', 'Personal'), ('team', 'Team'), ('store', 'Store'), ('company', 'Company')],
        required=True, default='store')
    currency_id = fields.Many2one(
        'res.currency', required=True, default=lambda self: self.env.company.currency_id)
    participant_count = fields.Integer(copy=False)
    participant_employee_ids = fields.Many2many(
        'hr.employee', 'incentive_contest_employee_rel', 'contest_id', 'employee_id',
        string='Participating employees', copy=False)
    last_refresh_at = fields.Datetime(copy=False)

    min_margin_percent = fields.Float(digits=(16, 4))
    exclude_returns = fields.Boolean(default=True)
    duplicate_customer_control = fields.Boolean()

    budget_amount = fields.Monetary(currency_field='currency_id', groups=MONEY_GROUPS)
    approved_cost = fields.Monetary(
        currency_field='currency_id', groups=MONEY_GROUPS, compute='_compute_approved_cost', store=True)
    remaining_budget = fields.Monetary(
        currency_field='currency_id', groups=MONEY_GROUPS, compute='_compute_approved_cost', store=True)
    max_rank_prize_cost = fields.Monetary(
        currency_field='currency_id', compute='_compute_max_rank_prize_cost', store=True,
        groups=MONEY_GROUPS)
    budget_approver_id = fields.Many2one('res.users', copy=False, ondelete='restrict')
    budget_approved_at = fields.Datetime(copy=False)

    overlay_mode = fields.Selection([('per_unit', 'Per unit'), ('percent', 'Percent of net sales')])
    overlay_unit_amount = fields.Monetary(currency_field='currency_id', groups=MONEY_GROUPS)
    overlay_rate_percent = fields.Float(digits=(16, 4))
    scale_factor = fields.Float(digits=(12, 6), default=1.0, copy=False, groups=MONEY_GROUPS)

    cancel_reason = fields.Text(copy=False)
    cancelled_by_id = fields.Many2one('res.users', copy=False, ondelete='restrict')

    milestone_ids = fields.One2many(
        'incentive.contest.milestone', 'contest_id', string='Milestones', copy=True)
    prize_ids = fields.One2many(
        'incentive.contest.prize', 'contest_id', string='Prizes', copy=False)
    participant_ids = fields.One2many(
        'incentive.contest.participant', 'contest_id', string='Participants', copy=False)
    entry_ids = fields.One2many('incentive.contest.entry', 'contest_id', string='Excluded sales', copy=False)
    award_ids = fields.One2many('incentive.contest.award', 'contest_id', string='Awards', copy=False)

    _budget_not_negative = models.Constraint(
        'CHECK (budget_amount >= 0)', 'The budget cannot be negative.')
    _grace_not_negative = models.Constraint(
        'CHECK (return_grace_days >= 0)', 'The return grace period cannot be negative.')
    _margin_percent_range = models.Constraint(
        'CHECK (min_margin_percent >= 0 AND min_margin_percent <= 100)',
        'The minimum margin must be between 0 and 100 percent.')

    @api.constrains('date_start', 'date_end')
    def _check_dates(self) -> None:
        """Requirements: FR-SAP2-0001. The end date cannot be before the start date."""
        if self.filtered(lambda c: c.date_start and c.date_end and c.date_end < c.date_start):
            raise ValidationError(_('The end date cannot be before the start date.'))

    @api.constrains('tie_break', 'secondary_measure', 'kind', 'overlay_mode')
    def _check_kind_terms(self) -> None:
        """Requirements: FR-SAP2-0001. A secondary tie-break needs its measure, an overlay its mode."""
        for contest in self:
            if contest.tie_break == 'secondary' and not contest.secondary_measure:
                raise ValidationError(_('Choose the secondary measure used to break ties.'))
            if contest.kind == 'overlay' and not contest.overlay_mode:
                raise ValidationError(_('Choose how the campaign overlay pays: per unit or by percent.'))

    @api.depends('date_end', 'return_grace_days')
    def _compute_awards_open_date(self) -> None:
        """Requirements: FR-SAP2-0001. Awards open the day after the return grace period."""
        for contest in self:
            contest.awards_open_date = (
                contest.date_end + timedelta(days=contest.return_grace_days + 1) if contest.date_end else False)

    @api.depends('budget_amount', 'award_ids.state', 'award_ids.cost_value')
    def _compute_approved_cost(self) -> None:
        """Requirements: FR-SAP2-0016. Cost of approved and fulfilled awards against the budget."""
        for contest in self:
            awards = contest.award_ids.filtered(lambda a: a.state in ('approved', 'fulfilled'))
            contest.approved_cost = sum(awards.mapped('cost_value'))
            contest.remaining_budget = contest.budget_amount - contest.approved_cost

    @api.depends('prize_ids.basis', 'prize_ids.cost', 'prize_ids.rank_count')
    def _compute_max_rank_prize_cost(self) -> None:
        """Requirements: FR-SAP2-0016. Most the rank prizes can cost: cost of one winner times the ranks covered."""
        for contest in self:
            rank_prizes = contest.prize_ids.filtered(lambda p: p.basis == 'rank')
            contest.max_rank_prize_cost = sum(p.cost * p.rank_count for p in rank_prizes)

    def copy(self, default: dict | None = None) -> 'IncentiveContest':
        """Requirements: FR-SAP2-0023. A copy is a draft that keeps the milestones and prizes.

        The prizes are copied here, not by the field, so that a milestone prize points at the copied
        milestone of the new contest and never at the original one.
        """
        new_contests = super().copy(default)
        prize_vals = []
        for old, new in zip(self, new_contests):
            new_by_threshold = {m.threshold: m for m in new.milestone_ids}
            for prize in old.prize_ids:
                vals = {'contest_id': new.id}
                if prize.milestone_id:
                    vals['milestone_id'] = new_by_threshold[prize.milestone_id.threshold].id
                prize_vals += prize.copy_data(vals)
        self.env['incentive.contest.prize'].create(prize_vals)
        return new_contests

    def unlink(self):
        """Requirements: FR-SAP2-0023. Only an unused draft is deleted; otherwise archive or cancel it."""
        for contest in self:
            if contest.state != 'draft' or contest.participant_ids or contest.entry_ids or contest.award_ids:
                raise IncentiveRefusal(
                    'in_use',
                    _('Contest "%s" is in use and cannot be deleted. Archive or cancel it instead.', contest.name))
        return super().unlink()

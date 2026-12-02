from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc import money, prorate

APPROVED_STATES = ('approved', 'scheduled', 'active', 'suspended', 'expired')
ASSIGNEE_FIELD = {'employee': 'employee_id', 'team': 'team_id', 'store': 'pos_config_id'}
FULL_ALLOCATION = 100.0


class IncentiveTargetAssignment(models.Model):
    """A target handed to an employee, team or store for a span of days, with a share of it.

    Requirements: FR-SAP-0005, FR-SAP-0006
    """
    _name = 'incentive.target.assignment'
    _description = 'Incentive Target Assignment'
    _order = 'date_from desc, id'
    _check_company_auto = True

    target_id = fields.Many2one(
        'incentive.target', string='Target', required=True, ondelete='cascade', index=True, check_company=True)
    company_id = fields.Many2one(related='target_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='target_id.currency_id')
    measure = fields.Selection(related='target_id.measure', store=True)
    assignee_type = fields.Selection(
        [('employee', 'Employee'), ('team', 'Team'), ('store', 'Store')], required=True, default='employee')
    employee_id = fields.Many2one('hr.employee', string='Employee', ondelete='restrict', check_company=True, index='btree_not_null')
    team_id = fields.Many2one('crm.team', string='Team', ondelete='restrict', check_company=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', check_company=True)
    date_from = fields.Date(
        required=True, compute='_compute_dates', store=True, readonly=False, precompute=True,
        help="First day the assignee carries the target.")
    date_to = fields.Date(
        required=True, compute='_compute_dates', store=True, readonly=False, precompute=True,
        help="Last day the assignee carries the target, included.")
    allocation_percent = fields.Float(
        string='Allocation (%)', default=FULL_ALLOCATION, digits=(5, 2),
        help="The share of the target this assignment carries. Assignments of the same person for the same "
             "measure and days may overlap only when their allocations stay within 100%.")
    state = fields.Selection([('active', 'Active'), ('ended', 'Ended')], required=True, default='active', index=True)
    prorated_value = fields.Monetary(
        compute='_compute_prorated_value', store=True, currency_field='currency_id',
        help="The target value for the calendar days of the assignment inside the target period.")

    @api.depends('target_id.date_from', 'target_id.date_to')
    def _compute_dates(self):
        for assignment in self:
            assignment.date_from = assignment.date_from or assignment.target_id.date_from
            assignment.date_to = assignment.date_to or assignment.target_id.date_to

    @api.depends('target_id.target_amount', 'target_id.date_from', 'target_id.date_to',
                 'target_id.currency_id', 'target_id.plan_id.version_ids.proration',
                 'target_id.plan_id.version_ids.state', 'target_id.plan_id.version_ids.date_start',
                 'target_id.plan_id.version_ids.date_end', 'date_from', 'date_to')
    def _compute_prorated_value(self):
        for assignment in self:
            target = assignment.target_id
            if not (target and assignment.date_from and assignment.date_to):
                assignment.prorated_value = 0.0
                continue
            version = assignment._proration_version()
            if version and not version.proration:
                # the plan version covering the target says no proration: the assignee carries the whole target
                assignment.prorated_value = target.target_amount
                continue
            share = prorate.prorate(
                money.to_decimal(target.target_amount), (target.date_from, target.date_to),
                (assignment.date_from, assignment.date_to))
            assignment.prorated_value = target.currency_id.round(float(share)) if target.currency_id else float(share)

    def _proration_version(self):
        """The one approved plan version of the target's plan that covers the target's first day, or none.

        Requirements: FR-SAP-0006
        """
        self.ensure_one()
        start = self.target_id.date_from
        covering = self.target_id.plan_id.version_ids.filtered(
            lambda v: v.state in APPROVED_STATES and v.date_start <= start and (not v.date_end or v.date_end >= start))
        return covering.sorted(lambda v: (v.date_start, v.number), reverse=True)[:1]

    @api.depends('target_id.name', 'assignee_type', 'employee_id', 'team_id', 'pos_config_id')
    def _compute_display_name(self):
        for assignment in self:
            assignee = assignment[ASSIGNEE_FIELD[assignment.assignee_type]].display_name or ''
            assignment.display_name = ' – '.join(part for part in (assignment.target_id.name, assignee) if part)

    @api.constrains('assignee_type', 'employee_id', 'team_id', 'pos_config_id')
    def _check_assignee(self):
        """Refuse an assignment without the assignee its type names.

        Requirements: FR-SAP-0005
        """
        for assignment in self:
            if not assignment[ASSIGNEE_FIELD[assignment.assignee_type]]:
                raise ValidationError(self.env._("Choose the %s the target is assigned to.", assignment.assignee_type))

    @api.constrains('date_from', 'date_to', 'allocation_percent')
    def _check_dates_and_allocation(self):
        """Refuse reversed dates and an allocation outside 0-100%.

        Requirements: FR-SAP-0005
        """
        for assignment in self:
            if assignment.date_to < assignment.date_from:
                raise ValidationError(self.env._("An assignment cannot end before it starts."))
            if not 0 < assignment.allocation_percent <= FULL_ALLOCATION:
                raise ValidationError(self.env._("The allocation must be above 0% and at most 100%."))

    def _overlapping(self):
        """The other active assignments of the same assignee and measure that share a day with this one."""
        self.ensure_one()
        field_name = ASSIGNEE_FIELD[self.assignee_type]
        return self.search([
            ('id', '!=', self.id), ('state', '=', 'active'), ('company_id', '=', self.company_id.id),
            ('assignee_type', '=', self.assignee_type), (field_name, '=', self[field_name].id),
            ('measure', '=', self.measure),
            ('date_from', '<=', self.date_to), ('date_to', '>=', self.date_from)])

    @api.constrains('state', 'target_id', 'assignee_type', 'employee_id', 'team_id', 'pos_config_id',
                    'date_from', 'date_to', 'allocation_percent')
    def _check_overlap(self):
        """Refuse an active assignment that overlaps another of the same assignee and measure.

        Requirements: FR-SAP-0005

        Overlap is allowed only when the allocations of the overlapping assignments stay
        within 100%; the refusal names the assignment it overlaps.
        """
        for assignment in self.filtered(lambda a: a.state == 'active'):
            others = assignment._overlapping()
            if others and float_compare(
                    assignment.allocation_percent + sum(others.mapped('allocation_percent')),
                    FULL_ALLOCATION, precision_digits=2) > 0:
                raise ValidationError(self.env._(
                    "Overlaps assignment %(names)s: allocations of the same person for the same measure "
                    "and days must total at most 100%%.", names=', '.join(others.mapped('display_name'))))

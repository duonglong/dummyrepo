from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.target import publish as publish_service
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.target.publish import (
    TARGET_SERVICE_CONTEXT_KEY, TARGET_SERVICE_TOKEN,
)

# fields only the publish service writes
SERVICE_FIELDS = ('state', 'version_no', 'approver_id', 'published_at', 'previous_version_id',
                  'revision_reason', 'effective_date')
# what a published version still accepts from a person: archiving
EDITABLE_WHEN_PUBLISHED = ('active',)
# the field that names the target of each level that has one
LEVEL_FIELD = {'region': 'region_id', 'store': 'pos_config_id', 'pos_config': 'pos_config_id',
               'team': 'team_id', 'employee': 'employee_id'}


class IncentiveTarget(models.Model):
    """A target of one level, measure and period; read-only once published, revised in new versions.

    Requirements: FR-SAP-0001, FR-SAP-0004
    """
    _name = 'incentive.target'
    _description = 'Incentive Target'
    _order = 'date_from desc, name, version_no desc, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company,
        help="The company this target belongs to.")
    plan_id = fields.Many2one('incentive.plan', string='Plan', ondelete='restrict', check_company=True)
    level = fields.Selection([
        ('company', 'Company'), ('region', 'Region'), ('store', 'Store'), ('pos_config', 'Till'),
        ('team', 'Team'), ('channel', 'Channel'), ('employee', 'Employee'), ('category', 'Category'),
        ('product', 'Product'), ('campaign', 'Campaign'),
    ], required=True, default='store', help="What the target is set for.")
    region_id = fields.Many2one('incentive.region', string='Region', ondelete='restrict', check_company=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', check_company=True)
    team_id = fields.Many2one('crm.team', string='Team', ondelete='restrict', check_company=True)
    employee_id = fields.Many2one('hr.employee', string='Employee', ondelete='restrict', check_company=True)
    channel = fields.Selection([('pos', 'POS'), ('sale', 'Sales')], help="The channel of a channel-level target.")
    product_categ_id = fields.Many2one('product.category', string='Product Category', ondelete='restrict')
    product_id = fields.Many2one('product.product', string='Product', ondelete='restrict', check_company=True)
    measure = fields.Selection([
        ('amount', 'Amount'), ('quantity', 'Quantity'), ('margin', 'Margin'),
        ('new_customers', 'New customers'), ('upt', 'Units per transaction'),
        ('aov', 'Average order value'), ('attachment', 'Attachment rate'), ('collected', 'Collected amount'),
    ], help="What is counted towards the target. Required: a target without a measure is refused with a message.")
    period_type = fields.Selection([
        ('day', 'Day'), ('week', 'Week'), ('month', 'Month'), ('quarter', 'Quarter'),
        ('campaign', 'Campaign'), ('fiscal_year', 'Fiscal year'),
    ], required=True, default='month')
    date_from = fields.Date(required=True, help="First day of the target period.")
    date_to = fields.Date(required=True, help="Last day of the target period, included.")
    target_amount = fields.Monetary(string='Value', currency_field='currency_id', required=True)
    currency_id = fields.Many2one(
        'res.currency', required=True, ondelete='restrict',
        compute='_compute_currency_id', store=True, readonly=False, precompute=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('published', 'Published'), ('superseded', 'Superseded')],
        required=True, default='draft', copy=False, index=True)
    version_no = fields.Integer(string='Version', default=1, copy=False, readonly=True)
    approver_id = fields.Many2one('res.users', string='Published By', copy=False, readonly=True, ondelete='restrict')
    published_at = fields.Datetime(copy=False, readonly=True)
    parent_id = fields.Many2one(
        'incentive.target', string='Parent Target', ondelete='restrict', copy=False, index='btree_not_null',
        check_company=True, help="The target this one was distributed from.")
    previous_version_id = fields.Many2one(
        'incentive.target', string='Revises', ondelete='restrict', copy=False, readonly=True,
        index='btree_not_null', help="The published version this one replaces.")
    revision_reason = fields.Char(copy=False, readonly=True)
    effective_date = fields.Date(copy=False, readonly=True, help="The day a revision takes effect.")
    assignment_ids = fields.One2many('incentive.target.assignment', 'target_id', string='Assignments', copy=False)

    @api.depends('company_id')
    def _compute_currency_id(self):
        for target in self:
            target.currency_id = target.company_id.currency_id

    @api.constrains('measure')
    def _check_measure(self):
        """Refuse a target without a measure.

        Requirements: FR-SAP-0001
        """
        if self.filtered(lambda target: not target.measure):
            raise ValidationError(self.env._("A measure is required."))

    @api.constrains('measure')
    def _check_assignments_on_measure(self):
        """A new measure is checked against the assignments of the target for overlap again.

        Requirements: FR-SAP-0005
        """
        self.assignment_ids._check_overlap()

    @api.constrains('level', 'region_id', 'pos_config_id', 'team_id', 'employee_id')
    def _check_level_reference(self):
        """Refuse a target whose level names a store, region, team or employee it does not carry.

        Requirements: FR-SAP-0001
        """
        for target in self:
            field_name = LEVEL_FIELD.get(target.level)
            if field_name and not target[field_name]:
                raise ValidationError(self.env._(
                    "A %(level)s target needs its %(field)s.",
                    level=dict(target._fields['level']._description_selection(self.env))[target.level].lower(),
                    field=target._fields[field_name].string.lower()))

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        """Refuse a period that ends before it starts.

        Requirements: FR-SAP-0001
        """
        if self.filtered(lambda target: target.date_to < target.date_from):
            raise ValidationError(self.env._("The target period cannot end before it starts."))

    def _is_service_call(self):
        return self.env.context.get(TARGET_SERVICE_CONTEXT_KEY) is TARGET_SERVICE_TOKEN

    def _refuse_service_fields(self, vals):
        if not self._is_service_call() and set(vals) & set(SERVICE_FIELDS):
            raise IncentiveRefusal(
                self.env._("The state and version of a target change through Publish and Revise."), 'target_service')

    @api.model_create_multi
    def create(self, vals_list):
        """Create draft targets; only the revision service starts one in another state.

        Requirements: FR-SAP-0001, FR-SAP-0004
        """
        if not self._is_service_call():
            for vals in vals_list:
                self._refuse_service_fields({key: value for key, value in vals.items()
                                             if key not in ('state', 'version_no') or value not in ('draft', 1)})
        targets = super().create(vals_list)
        if not self._is_service_call() and targets.filtered(
                lambda target: target.state != 'draft' or target.published_at or target.approver_id):
            raise IncentiveRefusal(self.env._("A new target starts as a draft."), 'target_service')
        return targets

    def write(self, vals):
        """Write targets; a published version accepts nothing but archiving (superseding is the service's).

        Requirements: FR-SAP-0004
        """
        self._refuse_service_fields(vals)
        locked = self.filtered(lambda target: target.state != 'draft')
        if locked and set(vals) - set(EDITABLE_WHEN_PUBLISHED) and not (
                self._is_service_call() and vals == {'state': 'superseded'}):
            raise IncentiveRefusal(
                self.env._("A published version cannot change. Revise it to create a new version."), 'target_published')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        """Refuse the deletion of a published version; archive it instead.

        Requirements: FR-SAP-0004
        """
        if self.filtered(lambda target: target.state != 'draft'):
            raise IncentiveRefusal(self.env._("A published target cannot be deleted. Archive it."), 'target_published')

    def action_publish(self):
        """Publish the targets as read-only versions.

        Requirements: FR-SAP-0004
        """
        publish_service.publish(self)
        return True

    def action_revise(self):
        """Open the revision dialog of a published target.

        Requirements: FR-SAP-0004
        """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'incentive.target.revise.wizard', 'view_mode': 'form',
            'target': 'new', 'context': {'default_target_id': self.id, 'default_new_value': self.target_amount},
        }


class IncentiveTargetReviseWizard(models.TransientModel):
    """The dialog of the Revise button: the new value, the day it takes effect and the reason.

    Requirements: FR-SAP-0004
    """
    _name = 'incentive.target.revise.wizard'
    _description = 'Revise Target'

    target_id = fields.Many2one('incentive.target', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='target_id.currency_id')
    new_value = fields.Monetary(currency_field='currency_id', required=True)
    effective_date = fields.Date(required=True, default=fields.Date.context_today)
    reason = fields.Char(required=True)

    def action_revise(self):
        """Create the next version of the target as a draft and open it.

        Requirements: FR-SAP-0004
        """
        self.ensure_one()
        revision = publish_service.revise(self.target_id, self.new_value, self.effective_date, self.reason)['revision']
        return {
            'type': 'ir.actions.act_window', 'res_model': 'incentive.target', 'res_id': revision.id,
            'view_mode': 'form', 'target': 'current',
        }

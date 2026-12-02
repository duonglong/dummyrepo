from calendar import monthrange

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.close import period as period_service

STATE_CONTEXT_KEY = 'incentive_period_state_service'
# The context value is an object only this process holds: a client can send a key, never this object.
STATE_SERVICE = object()
LOCKED_FIELDS = ('company_id', 'date_from', 'date_to')


class IncentivePeriod(models.Model):
    """A calendar period of one company: open, then frozen, then locked.

    Requirements: FR-SAP-0048, BR-SAP-0006
    """
    _name = 'incentive.period'
    _description = 'Incentive Period'
    _order = 'company_id, date_from desc'
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    state = fields.Selection([
        ('open', 'Open'), ('frozen', 'Frozen'), ('locked', 'Locked'),
    ], default='open', required=True, readonly=True, index=True, copy=False)
    frozen_on = fields.Datetime(readonly=True, copy=False)
    locked_on = fields.Datetime(readonly=True, copy=False)
    created_by_source = fields.Char(
        string='Created by a sale', readonly=True, copy=False,
        help='The record whose placement created this month, when it was not created by hand.')
    anomaly_ids = fields.One2many('incentive.period.anomaly', 'period_id', readonly=True)
    anomaly_count = fields.Integer(compute='_compute_anomaly_count')

    _period_uniq = models.Constraint(
        'UNIQUE(company_id, date_from, date_to)', 'A period with these dates already exists for the company.')
    _period_dates = models.Constraint('CHECK(date_from <= date_to)', 'A period cannot end before it starts.')

    @api.constrains('date_from', 'date_to')
    def _check_calendar_month(self):
        """A period is one whole calendar month, so periods of a company never overlap.

        Requirements: BR-SAP-0006, FR-SAP-0048
        """
        for period in self:
            first = period.date_from.replace(day=1)
            last = first.replace(day=monthrange(first.year, first.month)[1])
            if period.date_from != first or period.date_to != last:
                raise ValidationError(self.env._('A period is one whole calendar month.'))

    @api.depends('anomaly_ids')
    def _compute_anomaly_count(self):
        for period in self:
            period.anomaly_count = len(period.anomaly_ids)

    @api.model_create_multi
    def create(self, vals_list):
        """Create periods; every period starts open, whatever defaults or imports say.

        Requirements: FR-SAP-0048
        """
        periods = super().create(vals_list)
        if periods.filtered(lambda period: period.state != 'open' or period.frozen_on or period.locked_on):
            raise IncentiveRefusal(self.env._('A new period starts open.'), 'period_state')
        return periods

    def write(self, vals):
        """Refuse a state change outside the period service, and dates or company of a period that is not open.

        Requirements: FR-SAP-0048
        """
        if self.env.context.get(STATE_CONTEXT_KEY) is not STATE_SERVICE:
            if {'state', 'frozen_on', 'locked_on'} & set(vals):
                raise IncentiveRefusal(
                    self.env._('A period changes state with its Freeze or Lock action only.'), 'period_state')
            if set(LOCKED_FIELDS) & set(vals) and self.filtered(lambda period: period.state != 'open'):
                raise IncentiveRefusal(
                    self.env._('A frozen or locked period cannot change its dates or company.'), 'period_immutable')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_closed(self):
        if self.filtered(lambda period: period.state != 'open'):
            raise IncentiveRefusal(self.env._('A frozen or locked period cannot be deleted.'), 'period_immutable')

    def _apply_state(self, vals: dict) -> None:
        """Write state and stamps; only the period service calls this."""
        self.with_context(**{STATE_CONTEXT_KEY: STATE_SERVICE}).write(vals)

    def action_preview(self):
        """Run the preview: list the anomalies of the period.

        Requirements: FR-SAP-0048
        """
        for period in self:
            period_service.preview(period)

    def action_freeze(self):
        """Freeze the period: the input population is cut off.

        Requirements: FR-SAP-0048
        """
        for period in self:
            period_service.freeze(period)

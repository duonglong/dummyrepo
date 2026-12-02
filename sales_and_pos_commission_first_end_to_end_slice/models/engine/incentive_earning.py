from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import handlers  # noqa: F401  (handlers register at import)

# state -> the states an earning may move to (FR-SAP-0042); a state missing here is final
TRANSITIONS = {
    'estimated': ('pending',),
    'pending': ('earned', 'reversed'),
    'earned': ('held', 'approved', 'adjusted'),
    'held': ('earned', 'reversed'),
    'approved': ('exported', 'earned'),
    'exported': ('reconciled', 'adjusted'),
}
# an earning is created in one of these; every later state is reached by a move
START_STATES = ('estimated', 'pending', 'earned', 'held')
# the only column a write may touch, for the engine as for anyone else; statements add theirs later
MOVABLE_FIELDS = {'state'}
# the groups that may export the ledger: administrators, finance reviewers and detail viewers
EXPORT_GROUPS = (
    'sales_and_pos_commission_first_end_to_end_slice.group_incentive_admin',
    'sales_and_pos_commission_first_end_to_end_slice.group_incentive_reviewer',
    'sales_and_pos_commission_first_end_to_end_slice.group_incentive_detail_viewer')


class IncentiveEarning(models.Model):
    """One earning of the append-only ledger: the amount a participant earned on a source line, with its whole calculation.

    Requirements: BR-SAP-0001, BR-SAP-0002, FR-SAP-0040, FR-SAP-0041, FR-SAP-0042
    """
    _name = 'incentive.earning'
    _description = 'Incentive Earning'
    _order = 'id desc'
    _check_company_auto = True

    earning_key = fields.Char(
        required=True, copy=False, readonly=True,
        help="Source line, event, plan version, rule and participant: one earning for each.")
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company, index=True, readonly=True)
    period_id = fields.Many2one('incentive.period', string='Period', required=True, index=True, readonly=True,
                                check_company=True)
    state = fields.Selection([
        ('estimated', 'Estimated'), ('pending', 'Pending'), ('earned', 'Earned'), ('held', 'Held'),
        ('approved', 'Approved'), ('exported', 'Exported'), ('reconciled', 'Reconciled'),
        ('adjusted', 'Adjusted'), ('reversed', 'Reversed')],
        required=True, default='earned', index=True, readonly=True, copy=False)
    is_estimate = fields.Boolean(string='Estimate', readonly=True, help="Marks an amount that is not earned yet.")
    employee_id = fields.Many2one('hr.employee', string='Participant', required=True, ondelete='restrict',
                                  index=True, readonly=True, check_company=True)
    role_id = fields.Many2one('incentive.attribution.role', string='Role', ondelete='restrict', readonly=True)
    share_percent = fields.Float(string='Share (%)', digits=(16, 4), readonly=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', readonly=True,
                                    index='btree_not_null')
    version_id = fields.Many2one('incentive.plan.version', string='Plan Version', required=True,
                                 ondelete='restrict', index=True, readonly=True)
    rule_id = fields.Many2one('incentive.rule', string='Rule', required=True, ondelete='restrict', readonly=True)
    source_model = fields.Char(required=True, readonly=True)
    source_id = fields.Many2oneReference(string='Source', model_field='source_model', required=True, readonly=True)
    source_line_model = fields.Char(readonly=True)
    source_line_id = fields.Integer(string='Source Line', readonly=True)
    pos_order_id = fields.Many2one('pos.order', string='POS Order', ondelete='set null', readonly=True,
                                   index='btree_not_null')
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', ondelete='set null', readonly=True,
                                    index='btree_not_null')
    event_type = fields.Char(required=True, readonly=True)
    currency_id = fields.Many2one('res.currency', string='Plan Currency', required=True, readonly=True)
    source_currency_id = fields.Many2one('res.currency', string='Source Currency', required=True, readonly=True)
    conversion_rate = fields.Float(digits=(12, 6), readonly=True,
                                   help="What Odoo's stored rates give for one unit of the source currency in the plan currency.")
    rate_date = fields.Date(readonly=True, help="The sale date the currency rate was taken on.")
    eligible_base = fields.Monetary(readonly=True, help="The part of the sale that earns, in the plan currency.")
    rate = fields.Float(digits=(16, 4), readonly=True, help="The percentage applied to the base.")
    formula = fields.Char(readonly=True)
    calculated_amount = fields.Monetary(readonly=True, help="What the rule gives before any limit.")
    amount = fields.Monetary(readonly=True)
    capped_amount = fields.Monetary(readonly=True, help="The part of the calculated amount cut off by a limit.")
    credit_id = fields.Many2one('incentive.credit', string='Credit', ondelete='restrict', readonly=True,
                                index='btree_not_null', check_company=True)
    hold_ids = fields.One2many('incentive.hold', 'earning_id', string='Holds', readonly=True)
    hold_count = fields.Integer(compute='_compute_hold_count')

    _earning_key_uniq = models.Constraint('UNIQUE(earning_key)', 'This earning already exists.')
    _company_period_idx = models.Index('(company_id, period_id)')
    _employee_period_idx = models.Index('(employee_id, period_id)')

    @api.depends('hold_ids')
    def _compute_hold_count(self):
        for earning in self:
            earning.hold_count = len(earning.hold_ids)

    @api.model_create_multi
    def create(self, vals_list):
        """Create earnings; one may start only in a state that no move is needed to reach.

        Requirements: BR-SAP-0001, FR-SAP-0042
        """
        for vals in vals_list:
            state = vals.get('state', 'earned')
            if state not in START_STATES:
                raise IncentiveRefusal(
                    self.env._('An earning cannot start in the state %(state)s.', state=state), 'transition_refused')
        return super().create(vals_list)

    def write(self, vals):
        """Allow a state move along the lifecycle only; refuse an edit of anything the earning stored.

        Requirements: BR-SAP-0001, FR-SAP-0042
        """
        if set(vals) - MOVABLE_FIELDS:
            raise IncentiveRefusal(
                self.env._('An earning cannot be edited: ask for an adjustment instead.'), 'ledger_immutable')
        new_state = vals.get('state')
        if new_state:
            for earning in self.filtered(lambda e: e.state != new_state):
                if new_state not in TRANSITIONS.get(earning.state, ()):
                    raise IncentiveRefusal(
                        self.env._('An earning cannot move from %(old)s to %(new)s.', old=earning.state, new=new_state),
                        'transition_refused')
        result = super().write(vals)
        if new_state:
            # a move is final the moment it is made: whoever reads the table next (a job, a report) sees it
            self.flush_recordset(['state'])
        return result

    def export_data(self, fields_to_export):
        """Export earnings only for administrators, reviewers and detail viewers, whatever else the user may export.

        Screen check UX-SAP-003: export limited to the allowed roles.
        """
        if not any(self.env.user.has_group(group) for group in EXPORT_GROUPS):
            raise AccessError(self.env._('Only administrators, reviewers and detail viewers can export earnings.'))
        return super().export_data(fields_to_export)

    def unlink(self):
        """Refuse to delete an earning, for everyone.

        Requirements: BR-SAP-0001
        """
        raise IncentiveRefusal(self.env._('An earning cannot be deleted: ask for an adjustment instead.'), 'ledger_unlink')

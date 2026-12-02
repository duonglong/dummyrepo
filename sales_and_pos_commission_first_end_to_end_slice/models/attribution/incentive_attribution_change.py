from odoo import Command, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import change as change_service
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution import gaps as gaps_service
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

SOURCE_MODELS = [('sale.order', 'Sales Order'), ('pos.order', 'POS Order')]
SERVICE_KEY = change_service.CHANGE_CONTEXT_KEY
SERVICE = change_service.CHANGE_SENTINEL


class IncentiveAttributionChange(models.Model):
    """A request to change the credit of an order after capture, held until a manager signs it off.

    Requirements: FR-SAP-0023, BR-SAP-0003, BR-SAP-0004
    """
    _name = 'incentive.attribution.change'
    _description = 'Credit Change'
    _order = 'id desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    source_model = fields.Selection(SOURCE_MODELS, required=True, readonly=True)
    source_id = fields.Many2oneReference(string='Order', model_field='source_model', required=True, readonly=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', readonly=True, index='btree_not_null')
    requester_id = fields.Many2one('res.users', string='Requested by', readonly=True, ondelete='restrict', index=True)
    reason = fields.Text(required=True, readonly=True, help="Why the credit changes, for example who closed the deal.")
    state = fields.Selection(
        [('pending', 'Pending'), ('approved', 'Approved'), ('refused', 'Refused')],
        required=True, default='pending', readonly=True, copy=False, index=True)
    is_adjustment = fields.Boolean(
        readonly=True, copy=False, help="Raised on a locked period: it needs an adjustment, not a direct change.")
    reason_code_id = fields.Many2one('incentive.reason.code', readonly=True, copy=False)
    approver_id = fields.Many2one('res.users', string='Decided by', readonly=True, copy=False, ondelete='restrict')
    decided_on = fields.Datetime(readonly=True, copy=False)
    decision_note = fields.Char(string='Refusal reason', copy=False, help="Why the change is refused.")
    line_ids = fields.One2many('incentive.attribution.change.line', 'change_id', string='Credit', copy=False)
    employee_id = fields.Many2one(
        'hr.employee', string='Employee', compute='_compute_employee_id', store=True, index=True,
        help="The first person whose credit changes: whoever has credit now, else the first new one.")

    @api.depends('line_ids.employee_id', 'line_ids.old_share_percent')
    def _compute_employee_id(self):
        for change in self:
            lines = change.line_ids
            change.employee_id = (lines.filtered('old_share_percent') or lines)[:1].employee_id

    @api.model_create_multi
    def create(self, vals_list):
        """Create pending requests for the source an order id names; the stored result is always pending.

        The requester is the calling user and the company is the order's. The credit now captured is
        added to the lines as their old share. A locked period, an unreadable source or a split that breaks
        the plan refuses the request.

        Requirements: FR-SAP-0023, BR-SAP-0003
        """
        adjustment = self.env.context.get(change_service.ADJUSTMENT_CONTEXT_KEY) is change_service.ADJUSTMENT_SENTINEL
        vals_list = [self._with_source(dict(vals, requester_id=self.env.user.id), adjustment) for vals in vals_list]
        changes = super(IncentiveAttributionChange, self.with_context(**{SERVICE_KEY: SERVICE})).create(vals_list)
        changes = changes.with_env(self.env)
        for change in changes:
            change._complete_and_check(adjustment)
        return changes

    def _with_source(self, vals, adjustment):
        """Return ``vals`` with the order's company and store, after the order was checked to exist and be readable."""
        source = change_service.source_of(self.env, vals.get('source_model'), vals.get('source_id'))
        allowed = {'source_model', 'source_id', 'reason', 'line_ids', 'requester_id'}
        if adjustment:
            allowed |= {'is_adjustment', 'reason_code_id'}
        values = {k: v for k, v in vals.items() if k in allowed}
        values['line_ids'] = self._new_lines_only(values.get('line_ids'))
        if not adjustment:
            values.update(is_adjustment=False, reason_code_id=False)
        return dict(values, company_id=source.company_id.id,
                    pos_config_id=source.config_id.id if source._name == 'pos.order' else False)

    def _new_lines_only(self, commands):
        """Keep only the lines a request may bring: new ones with a person, a role and a new share."""
        allowed = {'employee_id', 'role_id', 'new_share_percent'}
        lines = []
        for command in commands or []:
            if not (isinstance(command, (list, tuple)) and len(command) == 3 and command[0] == Command.CREATE
                    and isinstance(command[2], dict) and set(command[2]) <= allowed):
                raise IncentiveRefusal(self.env._('A request holds new credit lines only.'), 'change_locked')
            lines.append(command)
        return lines

    def _complete_and_check(self, adjustment):
        """Refuse a locked period, add the old shares to the lines and check the new ones against the plan."""
        self.ensure_one()
        source = change_service.source_of(self.env, self.source_model, self.source_id)
        if change_service.source_period_state(source) == 'locked' and not adjustment:
            raise IncentiveRefusal(self.env._(
                "The period of this order is locked. Raise the change as an adjustment with the reason code "
                "%s.", change_service.ADJUSTMENT_REASON), 'period_locked')
        # Every credit group of the order is affected by an approval, so every person credited in any of
        # them is a line: the form, the access rules and the sign-off check all read the same people.
        old_shares = {}
        for row in change_service.captured_rows(self.env, self.source_model, self.source_id):
            key = (row.employee_id, row.role_id)
            old_shares[key] = max(old_shares.get(key, 0.0), row.share_percent)
        lines = self.env['incentive.attribution.change.line'].with_context(**{SERVICE_KEY: SERVICE})
        known = {(line.employee_id, line.role_id): line for line in self.line_ids}
        missing = []
        for (employee, role), share in old_shares.items():
            line = known.get((employee, role))
            if line:
                line.with_context(**{SERVICE_KEY: SERVICE}).write({'old_share_percent': share})
            else:
                missing.append({'change_id': self.id, 'employee_id': employee.id, 'role_id': role.id,
                                'old_share_percent': share, 'new_share_percent': 0.0})
        lines.create(missing)
        self.line_ids.flush_recordset()
        change_service.check_change_split(self)

    def write(self, vals):
        """Refuse every edit outside the sign-off service, except the refusal reason of a pending request.

        Requirements: FR-SAP-0023, BR-SAP-0004
        """
        if self.env.context.get(SERVICE_KEY) is not SERVICE and (set(vals) - {'decision_note'} or
                                                                  self.filtered(lambda c: c.state != 'pending')):
            raise IncentiveRefusal(self.env._('A credit change is decided with Approve or Refuse only.'), 'change_locked')
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_decided(self):
        if self.filtered(lambda change: change.state != 'pending'):
            raise IncentiveRefusal(self.env._('A decided credit change cannot be deleted.'), 'change_locked')

    def action_approve(self):
        """Approve the pending changes as the current user.

        Requirements: FR-SAP-0023
        """
        for change in self:
            change_service.approve(change, self.env.user)

    def action_refuse(self):
        """Refuse the pending changes as the current user, with the reason typed on each.

        Requirements: FR-SAP-0023
        """
        for change in self:
            change_service.refuse(change, self.env.user, change.decision_note)

    def action_open_log(self):
        """Open the audit events of these changes.

        Requirements: FR-SAP-0066
        """
        return {
            'type': 'ir.actions.act_window', 'name': self.env._('Log'), 'res_model': 'incentive.audit.event',
            'view_mode': 'list,form', 'domain': [('res_model', '=', self._name), ('res_id', 'in', self.ids)],
        }


class IncentiveAttributionChangeLine(models.Model):
    """One person's credit before and after a change: old and new share, 0 meaning none.

    Requirements: FR-SAP-0023
    """
    _name = 'incentive.attribution.change.line'
    _description = 'Credit Change Line'
    _order = 'change_id, id'
    _check_company_auto = True

    change_id = fields.Many2one('incentive.attribution.change', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='change_id.company_id', store=True, index=True)
    employee_id = fields.Many2one('hr.employee', required=True, ondelete='restrict', check_company=True)
    role_id = fields.Many2one('incentive.attribution.role', required=True, ondelete='restrict')
    old_share_percent = fields.Float(string='Old share (%)', readonly=True)
    new_share_percent = fields.Float(string='New share (%)')

    _share_range = models.Constraint(
        'CHECK(old_share_percent >= 0 AND old_share_percent <= 100 AND new_share_percent >= 0 '
        'AND new_share_percent <= 100)', 'A share must be between 0% and 100%.')

    @api.model_create_multi
    def create(self, vals_list):
        """Create lines with their request only.

        Requirements: FR-SAP-0023
        """
        if self.env.context.get(SERVICE_KEY) is not SERVICE:
            raise IncentiveRefusal(self.env._('Lines are written with the request only.'), 'change_locked')
        return super().create(vals_list)

    def write(self, vals):
        """Refuse an edit of a line outside the request itself.

        Requirements: FR-SAP-0023
        """
        if self.env.context.get(SERVICE_KEY) is not SERVICE:
            raise IncentiveRefusal(self.env._('A credit change cannot be edited after the request.'), 'change_locked')
        return super().write(vals)


class IncentiveAttributionGap(models.TransientModel):
    """One row of the list of orders without an attributable employee, session or store, for the current user.

    Requirements: FR-SAP-0025
    """
    _name = 'incentive.attribution.gap'
    _description = 'Attribution Gap'
    _order = 'reason, id'

    res_model = fields.Selection(SOURCE_MODELS, required=True, readonly=True)
    res_id = fields.Many2oneReference(string='Order', model_field='res_model', readonly=True)
    reason = fields.Char(readonly=True)
    employee_id = fields.Many2one('hr.employee', string='Assign to')
    note = fields.Char(string='Reason for the change')

    @api.model
    def action_open_gaps(self):
        """Refresh the current user's gap rows for the open periods of their companies and open them.

        Requirements: FR-SAP-0025
        """
        self.search([('create_uid', '=', self.env.uid)]).unlink()
        # sudo: a manager or supervisor may hold no right on periods; only which periods are open is read.
        periods = self.env['incentive.period'].sudo().search([
            ('state', '=', 'open'), ('company_id', 'in', self.env.companies.ids)])
        self.create([{'res_model': row['res_model'], 'res_id': row['res_id'], 'reason': row['reason']}
                     for period in periods for row in gaps_service.gaps(self.env, period)])
        return self.env['ir.actions.act_window']._for_xml_id(
            'sales_and_pos_commission_first_end_to_end_slice.incentive_attribution_gap_action')

    def action_assign_employee(self):
        """Ask for the chosen employee to get the whole credit of each order, as a change request.

        Requirements: FR-SAP-0025, FR-SAP-0023
        """
        changes = self.env['incentive.attribution.change']
        roles = {model: self.env.ref('sales_and_pos_commission_first_end_to_end_slice.role_' + code)
                 for model, code in (('pos.order', 'pos_cashier'), ('sale.order', 'deal_owner'))}
        for gap in self:
            if not gap.employee_id or not (gap.note or '').strip():
                raise UserError(self.env._('Choose the employee and give the reason for the change.'))
            role = roles[gap.res_model]
            changes |= change_service.request(
                self.env, self.env[gap.res_model].browse(gap.res_id),
                [{'employee_id': gap.employee_id.id, 'role_id': role.id, 'share_percent': 100.0}], gap.note)
        return {
            'type': 'ir.actions.act_window', 'name': self.env._('Credit Changes'),
            'res_model': changes._name, 'view_mode': 'list,form', 'domain': [('id', 'in', changes.ids)],
        }

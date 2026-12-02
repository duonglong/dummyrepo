from decimal import Decimal

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import (
    IncentiveRefusal, SplitError)
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.attribution.capture import (
    CAPTURE_CONTEXT_KEY, CAPTURE_SENTINEL)
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc import split
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc.types import Share



class IncentiveAttribution(models.Model):
    """The credit of a sale or POS order: the participants entered on it and the snapshot captured from them.

    Requirements: FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, BR-SAP-0003
    """
    _name = 'incentive.attribution'
    _description = 'Incentive Attribution'
    _order = 'source_model, source_id, line_id, id'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, default=lambda self: self.env.company)
    state = fields.Selection(
        [('participant', 'Participant'), ('captured', 'Captured')], required=True, default='participant',
        index=True, help="A participant is entered by hand on an order; a captured line is the credit stored when "
                         "the sale reached the counting milestone.")
    source_model = fields.Selection(
        [('sale.order', 'Sales Order'), ('pos.order', 'POS Order')], required=True, index=True)
    source_id = fields.Many2oneReference(model_field='source_model', required=True, index=True)
    line_id = fields.Integer(
        index=True, help="Id of the order line this credit is limited to. 0 means the whole order: every line "
                         "that has no credit row of its own.")
    order_id = fields.Many2one('sale.order', string='Sales Order', ondelete='set null', index=True,
        check_company=True, help="Set on a participant. Captured credit keeps its source in the source fields only.")
    order_line_id = fields.Many2one(
        'sale.order.line', string='Order Line', ondelete='set null', index=True, check_company=True)
    version_id = fields.Many2one('incentive.plan.version', string='Plan Version', ondelete='restrict', index=True)
    employee_id = fields.Many2one('hr.employee', required=True, ondelete='restrict', index=True, check_company=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', index='btree_not_null')
    role_id = fields.Many2one('incentive.attribution.role', required=True, ondelete='restrict')
    share_percent = fields.Float(
        string='Share (%)', required=True, default=100.0,
        help="Part of the credit this person gets, in percent. 70 gives 70% of the sale to them.")
    origin = fields.Selection([
        ('explicit', 'Explicit'),
        ('salesperson', 'Salesperson'),
        ('cashier', 'Cashier'),
        ('store_default', 'Store default'),
    ], required=True, default='explicit')

    _credit_key_uniq = models.UniqueIndex(
        "(source_model, source_id, line_id, version_id, employee_id, role_id) WHERE state = 'captured'",
        'This person already has this role on this sale for this plan version.')
    _share_range = models.Constraint(
        'CHECK(share_percent > 0 AND share_percent <= 100)', 'A share must be above 0% and at most 100%.')

    @api.model_create_multi
    def create(self, vals_list):
        """Create attributions; a participant entered on an order or line takes its source from it.

        Captured lines are written by the capture service only.

        Requirements: FR-SAP-0020, FR-SAP-0022
        """
        vals_list = [self._with_order_source(vals) for vals in vals_list]
        records = super().create(vals_list)
        if self.env.context.get(CAPTURE_CONTEXT_KEY) is not CAPTURE_SENTINEL and records.filtered(
                lambda r: r.state == 'captured'):
            raise IncentiveRefusal(self.env._('Credit is captured by the system only.'), 'capture_only')
        return records

    def _with_order_source(self, vals):
        """Return ``vals`` with the source fields of the order or line a participant hangs on."""
        line = self.env['sale.order.line'].browse(vals.get('order_line_id') or [])
        order = line.order_id or self.env['sale.order'].browse(vals.get('order_id') or [])
        if not order:
            return vals
        return {**vals, **{
            'order_id': order.id, 'company_id': order.company_id.id,
            'source_model': 'sale.order', 'source_id': order.id, 'line_id': line.id or 0,
        }}

    def write(self, vals):
        """Refuse every edit of a captured line: a change after capture needs a manager's sign-off.

        Requirements: BR-SAP-0003
        """
        if vals.get('state') == 'captured' or self.filtered(lambda r: r.state == 'captured'):
            raise IncentiveRefusal(
                self.env._('Captured credit cannot be edited; ask for a change instead.'), 'captured_immutable')
        return super().write(vals)

    def unlink(self):
        """Refuse to delete captured credit: a change after capture needs a manager's sign-off.

        Requirements: BR-SAP-0003
        """
        if self.filtered(lambda r: r.state == 'captured'):
            raise IncentiveRefusal(
                self.env._('Captured credit cannot be deleted; ask for a change instead.'), 'captured_immutable')
        return super().unlink()

    @api.constrains('order_id', 'order_line_id', 'source_model', 'source_id', 'line_id', 'state')
    def _check_participant_source(self):
        """Refuse a participant whose line is on another order, or whose source differs from its order or line.

        Requirements: FR-SAP-0022, BR-SAP-0003
        """
        for row in self.filtered(lambda r: r.state == 'participant'):
            line = row.order_line_id
            if line and line.order_id != row.order_id:
                raise ValidationError(self.env._('The order line does not belong to the order of this participant.'))
            if (row.source_model, row.source_id, row.line_id) != ('sale.order', row.order_id.id, line.id or 0):
                raise ValidationError(self.env._('A participant can only credit the order or line it hangs on.'))

    @api.constrains('share_percent', 'role_id', 'order_id', 'order_line_id')
    def _check_participant_split(self):
        """Refuse participants of one order or line whose shares total more than 100%.

        The plan's own cap and roles are checked when the credit is captured.

        Requirements: FR-SAP-0021, BR-SAP-0003
        """
        groups = {(row.order_id.id, row.order_line_id.id) for row in self if row.state == 'participant'}
        for order_id, line_id in groups:
            rows = self.search([
                ('state', '=', 'participant'), ('order_id', '=', order_id), ('order_line_id', '=', line_id or False)])
            try:
                split.allocate(
                    [Share(row.employee_id.id, row.role_id.name, Decimal(str(row.share_percent))) for row in rows],
                    Decimal('100'), {row.role_id.name for row in rows})
            except SplitError as error:
                raise ValidationError(str(error)) from error

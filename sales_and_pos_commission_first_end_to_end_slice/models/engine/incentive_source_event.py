from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError


class IncentiveSourceEvent(models.Model):
    """A keyed fact from native Sales, POS or invoicing that waits for the engine.

    Rows are inserted by the native hooks (services/engine/ingest.py) and moved by the engine.

    Requirements: FR-SAP-0039
    """
    _name = 'incentive.source.event'
    _description = 'Incentive Source Event'
    _order = 'id desc'
    _rec_name = 'event_key'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    event_key = fields.Char(required=True, readonly=True, copy=False)
    event_type = fields.Char(required=True, readonly=True, index=True)
    res_model = fields.Char(string='Model', required=True, readonly=True)
    res_id = fields.Many2oneReference(string='Record', model_field='res_model', required=True, readonly=True)
    event_date = fields.Date(required=True, readonly=True)
    paid_amount = fields.Monetary(currency_field='currency_id', readonly=True,
                                  help="Amount paid on the document at the time of the event, if the event carries one.")
    state = fields.Selection([('pending', 'Pending'), ('done', 'Done'), ('failed', 'Failed')],
                             required=True, default='pending', readonly=True, copy=False)
    error = fields.Text(readonly=True, copy=False)
    run_id = fields.Many2one('incentive.calculation.run', string='Run', readonly=True, ondelete='set null', copy=False,
                             check_company=True)
    attempts = fields.Integer(readonly=True, copy=False)

    _event_key_uniq = models.Constraint('unique(event_key)', 'This source event already exists.')
    _company_state_idx = models.Index('(company_id, state, id)')
    _document_idx = models.Index('(res_model, res_id, event_type)')

    def action_retry(self):
        """Put failed events back to pending so the next run takes them again (administrators only).

        Requirements: FR-SAP-0039
        """
        if not self.env.user.has_group('sales_and_pos_commission_first_end_to_end_slice.group_incentive_admin'):
            raise AccessError(_('Only an incentive administrator can retry events.'))
        self.check_access('read')
        if self.filtered(lambda event: event.state != 'failed'):
            raise UserError(_('Only failed events can be retried.'))
        # The model grants nobody write: this one write runs elevated, after the group and read checks above.
        self.sudo().write({'state': 'pending', 'error': False})
        return True

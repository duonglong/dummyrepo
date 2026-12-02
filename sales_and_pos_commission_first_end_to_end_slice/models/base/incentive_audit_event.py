from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.audit import AUDIT_SERVICE_CONTEXT_KEY
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal


class IncentiveAuditEvent(models.Model):
    """Protected audit trail of sensitive actions.

    Requirements: FR-SAP-0066
    """
    _name = 'incentive.audit.event'
    _description = 'Incentive Audit Event'
    _order = 'event_at desc, id desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    user_id = fields.Many2one('res.users', string='User', required=True, ondelete='restrict', readonly=True)
    event_at = fields.Datetime(string='Time', required=True, default=fields.Datetime.now, readonly=True)
    action = fields.Selection([
        ('plan_version_approved', 'Plan version approved'),
        ('plan_changed', 'Plan changed'),
        ('rule_changed', 'Rule changed'),
        ('target_changed', 'Target changed'),
        ('attribution_changed', 'Attribution changed'),
        ('run_executed', 'Calculation run'),
        ('adjustment_approved', 'Adjustment approved'),
        ('period_state_changed', 'Period state changed'),
        ('period_created', 'Period created'),
        ('export_created', 'Export created'),
        ('ownership_handover', 'Ownership handover'),
        ('access_group_changed', 'Access group changed'),
        ('store_default_changed', 'Store default employee changed'),
    ], required=True, readonly=True, index=True)
    res_model = fields.Char(string='Model', required=True, readonly=True)
    res_id = fields.Many2oneReference(string='Record', model_field='res_model', required=True, readonly=True)
    old_values = fields.Json(string='Old Values', readonly=True)
    new_values = fields.Json(string='New Values', readonly=True)
    note = fields.Text(readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        """Create events, only through the audit service.

        Requirements: FR-SAP-0066
        """
        if not self.env.context.get(AUDIT_SERVICE_CONTEXT_KEY):
            raise IncentiveRefusal(self.env._('Audit events are written by the system only.'), 'audit_immutable')
        return super().create(vals_list)

    def write(self, vals):
        """Refuse every edit of an audit event, superuser included.

        Requirements: FR-SAP-0066
        """
        raise IncentiveRefusal(self.env._('Audit events cannot be edited.'), 'audit_immutable')

    def unlink(self):
        """Refuse every deletion of an audit event, superuser included.

        Requirements: FR-SAP-0066
        """
        raise IncentiveRefusal(self.env._('Audit events cannot be deleted.'), 'audit_immutable')

from odoo import fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import (
    FROZEN_STATES, TermsEditorRecorder)


class IncentivePoolMember(TermsEditorRecorder, models.Model):
    """An employee's membership of a team or store pool of a plan.

    Requirements: FR-SAP-0009, FR-SAP-0011
    """
    _name = 'incentive.pool.member'
    _description = 'Incentive Pool Member'
    _order = 'plan_id, employee_id, id'
    _check_company_auto = True

    plan_id = fields.Many2one('incentive.plan', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one('res.company', related='plan_id.company_id', store=True, index=True)
    employee_id = fields.Many2one('hr.employee', required=True, ondelete='restrict', check_company=True)
    team_id = fields.Many2one('crm.team', ondelete='restrict', check_company=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', ondelete='restrict', check_company=True)
    allocation_percent = fields.Float(
        default=100.0, help="Share of this employee's pool work that goes to this team or store, in percent.")
    role_weight = fields.Float(default=1.0, help="Weight of the employee's role when the pool is shared.")
    date_from = fields.Date()
    date_to = fields.Date()

    def _editor_versions(self):
        """The versions of the plan that can still change: a pool member counts against all of them."""
        return self.plan_id.version_ids.filtered(lambda version: version.state not in FROZEN_STATES)

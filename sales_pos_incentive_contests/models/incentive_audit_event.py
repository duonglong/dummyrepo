from odoo import fields, models
from odoo.orm.models import MetaModel

MAIN_APP = 'sales_and_pos_commission_first_end_to_end_slice'


def main_app_defines(model_name: str) -> bool:
    """Tell whether the main incentive app already defines ``model_name``.

    The main app is built by other tasks. Until it holds a model this module
    needs, a minimal stand-in is declared here; once the main app defines it,
    the stand-in is dropped and this module only extends it.
    """
    return any(
        getattr(model, '_name', None) == model_name
        for model in MetaModel._module_to_models__.get(MAIN_APP, [])
    )


CONTEST_AUDIT_ACTIONS = [
    ('contest_submit', 'Contest submitted'),
    ('contest_budget_approve', 'Contest budget approved'),
    ('contest_award_propose', 'Contest awards proposed'),
    ('contest_award_approve', 'Contest award approved'),
    ('contest_award_refuse', 'Contest award refused'),
    ('contest_award_fulfil', 'Contest award fulfilled'),
    ('contest_cancel', 'Contest cancelled'),
]

if main_app_defines('incentive.audit.event'):

    class IncentiveAuditEvent(models.Model):
        """Requirements: FR-SAP2-0016. Contest money actions in the main app's audit trail."""
        _inherit = 'incentive.audit.event'

        action = fields.Selection(
            selection_add=CONTEST_AUDIT_ACTIONS,
            ondelete={code: 'cascade' for code, _label in CONTEST_AUDIT_ACTIONS})

else:

    class IncentiveAuditEventStandIn(models.Model):
        """Requirements: FR-SAP2-0016. Stand-in of the main app's audit trail until it is built."""
        _name = 'incentive.audit.event'
        _description = 'Incentive audit event'

        action = fields.Selection(CONTEST_AUDIT_ACTIONS, required=True)
        res_model = fields.Char()
        res_id = fields.Integer()
        note = fields.Text()

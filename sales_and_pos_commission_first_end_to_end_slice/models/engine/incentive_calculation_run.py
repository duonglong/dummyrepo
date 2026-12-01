from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import run as engine_run


class IncentiveCalculationRun(models.Model):
    """One pass of the engine over the pending source events of a company.

    Requirements: NFR-SAP-0006
    """
    _name = 'incentive.calculation.run'
    _description = 'Incentive Calculation Run'
    _order = 'id desc'
    _rec_name = 'started'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    started = fields.Datetime(readonly=True)
    finished = fields.Datetime(readonly=True)
    state = fields.Selection([
        ('running', 'Running'), ('done', 'Done'), ('partial', 'Done with failures')],
        required=True, default='running', readonly=True)
    done_count = fields.Integer(string='Done', readonly=True)
    failed_count = fields.Integer(string='Failed', readonly=True)
    pending_count = fields.Integer(string='Pending', readonly=True,
                                   help="Events still waiting for a run when this run ended.")
    queue_lag_seconds = fields.Integer(string='Queue Lag (s)', readonly=True,
                                       help="How long the oldest pending event had waited when this run ended.")
    event_ids = fields.One2many('incentive.source.event', 'run_id', string='Events', readonly=True)
    failed_event_ids = fields.One2many('incentive.source.event', 'run_id', string='Failed Events', readonly=True,
                                       domain=[('state', '=', 'failed')])

    @api.model
    def _cron_engine_run(self):
        """Process the pending events of every company the engine user may work in.

        Requirements: FR-SAP-0039
        """
        for company in self.env.user.company_ids:
            env = self.with_context(allowed_company_ids=[company.id]).env
            engine_run.process_pending(env, company)

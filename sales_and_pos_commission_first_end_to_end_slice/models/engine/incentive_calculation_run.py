import logging

from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import run as engine_run

_logger = logging.getLogger(__name__)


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
        """Process the pending events of every company the engine user may work in, batch by batch.

        Each batch is committed on its own (``_commit_progress``), so finished work survives a stop
        and the throughput is not capped at one batch per trigger (outside a cron run there is no
        progress to commit). A company is done when a batch took
        no event, and the whole job stops when the cron's time budget is spent.

        Requirements: FR-SAP-0039
        """
        self._reach_companies_with_pending_events()
        for company in self.env.user.company_ids:
            env = self.with_context(allowed_company_ids=[company.id]).env
            while True:
                stats = engine_run.process_pending(env, company)
                handled = stats.done + stats.failed
                if not handled:
                    break
                if self.env.context.get('ir_cron_progress_id') and not self.env['ir.cron']._commit_progress(
                        handled, remaining=stats.pending):
                    return

    @api.model
    def _reach_companies_with_pending_events(self):
        """Give the engine user every company that has pending events, and say so in the log.

        A company the user cannot reach is never processed and shows no run, so its events would
        wait for ever without a sign.

        Requirements: FR-SAP-0039, NFR-SAP-0006
        """
        self.env.cr.execute("SELECT DISTINCT company_id FROM incentive_source_event WHERE state = 'pending'")
        missing = {row[0] for row in self.env.cr.fetchall()} - set(self.env.user.company_ids.ids)
        if not missing:
            return
        _logger.warning('Incentive engine user cannot reach companies %s with pending events', sorted(missing))
        if self.env.user == self.env.ref('sales_and_pos_commission_first_end_to_end_slice.incentive_engine_user'):
            # elevated write: the technical user has no right to edit its own companies; only it, only these
            self.env.user.sudo().write({'company_ids': [(4, company_id) for company_id in sorted(missing)]})

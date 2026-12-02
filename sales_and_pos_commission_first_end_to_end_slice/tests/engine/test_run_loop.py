"""Own tests of the engine run loop.

Requirements: FR-SAP-0039, NFR-SAP-0006
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestRunLoop(M2Common):
    """Requirements: FR-SAP-0039, NFR-SAP-0006."""

    def _bulk_events(self, count, company=None):
        partner = self.env['res.partner'].create({'name': 'Bulk'})
        self.env.cr.execute(
            'INSERT INTO incentive_source_event (company_id, event_key, event_type, res_model, res_id, event_date, state, attempts) '
            "SELECT %s, 'bulk:' || g, 'probe_bulk', 'res.partner', %s, current_date, 'pending', 0 FROM generate_series(1, %s) g",
            ((company or self.company).id, partner.id, count))

    def test_1005_pending_events_take_two_passes(self):
        baseline = self.env['incentive.source.event'].search_count([('state', '=', 'pending')])
        self._bulk_events(1005)
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}):
            first = service('engine.run').process_pending(self.env, self.company)
            second = service('engine.run').process_pending(self.env, self.company)
        self.assertEqual((first.done, first.pending), (1000, baseline + 5))
        self.assertEqual((second.done, second.pending), (5, baseline))

    def test_events_point_to_the_run_that_took_them(self):
        self._bulk_events(2)
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}):
            stats = service('engine.run').process_pending(self.env, self.company)
        events = self.env['incentive.source.event'].search([('event_type', '=', 'probe_bulk')])
        self.assertEqual(events.run_id.ids, [stats.run_id])
        self.assertEqual(set(events.mapped('attempts')), {1})

    def test_a_failed_event_is_retried_and_the_retry_runs_it_again(self):
        self._bulk_events(1)
        calls = []

        def flaky(env, event):
            calls.append(event.id)
            if len(calls) == 1:
                raise ValueError('first time fails')

        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': flaky}), \
                mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            service('engine.run').process_pending(self.env, self.company)
            event = self.env['incentive.source.event'].search([('event_type', '=', 'probe_bulk')])
            self.assertEqual(event.state, 'failed')
            event.with_user(self.adm).action_retry()
            service('engine.run').process_pending(self.env, self.company)
        self.assertEqual((event.state, event.attempts, event.error), ('done', 2, False))

    def test_the_cron_method_runs_the_company_of_the_engine_user(self):
        engine_user = self.env.ref('sales_and_pos_commission_first_end_to_end_slice.incentive_engine_user')
        self._bulk_events(1, engine_user.company_id)
        Run = self.env['incentive.calculation.run']
        last = Run.search([], order='id desc', limit=1).id or 0
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}):
            Run.with_user(engine_user)._cron_engine_run()
        runs = Run.search([('id', '>', last)])
        self.assertEqual(runs.company_id, engine_user.company_ids)
        self.assertEqual(sum(runs.mapped('done_count')), 1)

    def test_the_cron_commits_each_batch_until_none_is_left(self):
        self._bulk_events(1005)
        Run = self.env['incentive.calculation.run'].with_context(ir_cron_progress_id=1)
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}), \
                patch.object(type(self.env['ir.cron']), '_commit_progress', return_value=60.0) as commit:
            Run._cron_engine_run()
        self.assertEqual([call.args[0] for call in commit.call_args_list], [1000, 5])
        self.assertFalse(self.env['incentive.source.event'].search_count([
            ('event_type', '=', 'probe_bulk'), ('state', '=', 'pending')]))

    def test_the_cron_stops_when_its_time_budget_is_spent(self):
        self._bulk_events(1005)
        Run = self.env['incentive.calculation.run'].with_context(ir_cron_progress_id=1)
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}), \
                patch.object(type(self.env['ir.cron']), '_commit_progress', return_value=0) as commit:
            Run._cron_engine_run()
        self.assertEqual(commit.call_count, 1)

    def test_a_run_skips_when_the_company_is_locked_by_another_run(self):
        self._bulk_events(1)
        original = type(self.env.cr).execute

        def locked(cursor, query, *args, **kwargs):
            if 'pg_try_advisory_xact_lock' in str(query):
                query, args = 'SELECT false', ()
            return original(cursor, query, *args, **kwargs)

        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}), \
                patch.object(type(self.env.cr), 'execute', locked):
            stats = service('engine.run').process_pending(self.env, self.company)
        self.assertEqual((stats.run_id, stats.done), (None, 0))

    def test_a_company_with_nothing_to_take_leaves_no_run(self):
        company_b = self.env['res.company'].create({'name': 'Run Company B'})
        runs = self.env['incentive.calculation.run'].search_count([])
        stats = service('engine.run').process_pending(self.env, company_b)
        self.assertEqual((stats.run_id, stats.done), (None, 0))
        self.assertEqual(self.env['incentive.calculation.run'].search_count([]), runs)

    def test_the_cron_leaves_a_company_the_engine_user_lacks_pending_and_warns(self):
        company_b = self.env['res.company'].create({'name': 'Run Company B'})
        engine_user = self.env.ref('sales_and_pos_commission_first_end_to_end_slice.incentive_engine_user')
        self._bulk_events(1, company_b)
        self.assertNotIn(company_b, engine_user.company_ids)
        with patch.dict(service('engine.run').HANDLERS, {'probe_bulk': lambda env, event: None}), \
                self.assertLogs('odoo.addons.sales_and_pos_commission_first_end_to_end_slice', 'WARNING') as logs:
            self.env['incentive.calculation.run'].with_user(engine_user)._cron_engine_run()
        event = self.env['incentive.source.event'].search(
            [('company_id', '=', company_b.id), ('event_type', '=', 'probe_bulk')])
        self.assertEqual(event.state, 'pending')
        self.assertNotIn(company_b, engine_user.company_ids)
        self.assertTrue(any(str(company_b.id) in line for line in logs.output))

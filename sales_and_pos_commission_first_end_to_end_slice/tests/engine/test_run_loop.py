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

    def _bulk_events(self, count):
        partner = self.env['res.partner'].create({'name': 'Bulk'})
        self.env.cr.execute(
            'INSERT INTO incentive_source_event (company_id, event_key, event_type, res_model, res_id, event_date, state, attempts) '
            "SELECT %s, 'bulk:' || g, 'probe_bulk', 'res.partner', %s, current_date, 'pending', 0 FROM generate_series(1, %s) g",
            (self.company.id, partner.id, count))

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
        self.env['incentive.calculation.run']._cron_engine_run()
        self.assertTrue(self.env['incentive.calculation.run'].search([('company_id', '=', self.company.id)]))

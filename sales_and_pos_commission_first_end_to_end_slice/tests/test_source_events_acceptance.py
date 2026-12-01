"""Acceptance tests of EMPTY-30 (source events, calculation runs, native hooks, the engine cron).

Requirements: BR-SAP-0010, FR-SAP-0039, NFR-SAP-0001, NFR-SAP-0006
Scenarios: SC-SAP-0039-1 (the queued half; the calculated and failed-currency halves need the ledger
and sit in test_ledger_acceptance.py under EMPTY-34)

Names the design leaves open (decided here, in the module note):
- the handler registry is the dict services.engine.run.HANDLERS {event_type: callable(env, event)};
  a test handler is put in with patch.dict, so the registry is not left changed;
- an event's Retry button is event.action_retry() (admin only) and sets a failed event back to pending;
- the run record is incentive.calculation.run with done_count, failed_count, pending_count,
  queue_lag_seconds and state; process_pending(env, company, limit=1000) writes it;
- the cron is found by the external id that holds 'incentive_engine_run', every 5 minutes, and its
  user is not the superuser;
- test events use a res.partner record and their own event types, so the key is
  '<model>:<id>:<event_type>' as the task states.
"""
from datetime import date
from unittest.mock import patch

from odoo import Command, SUPERUSER_ID
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common_m2 import M2Common, service


class EventCommon(M2Common):

    def _events(self, record=None, state=None):
        domain = [('company_id', '=', self.company.id)]
        if record is not None:
            domain += [('res_model', '=', record._name), ('res_id', '=', record.id)]
        if state:
            domain.append(('state', '=', state))
        return self.env['incentive.source.event'].search(domain, order='id')

    def _partner(self, name='Event partner'):
        return self.env['res.partner'].create({'name': name})

    def _record(self, event_type, record, day='2026-12-02', amount=None):
        service('engine.ingest').record_event(self.env, event_type, record, date.fromisoformat(day), amount)


@tagged('post_install', '-at_install')
class TestIngestAcceptance(EventCommon):
    """Requirements: FR-SAP-0039, BR-SAP-0010. Scenario: SC-SAP-0039-1 (queued half)."""

    def test_paid_pos_order_creates_one_pending_event(self):
        order = self._pos_order(self.anna, [(self._product('Queued item', 100.0), 1, 0.0)])
        events = self._events(order)
        self.assertEqual(len(events), 1)
        self.assertEqual(events.state, 'pending')
        self.assertEqual(events.event_key, 'pos.order:%d:pos_paid' % order.id)

    def test_native_pos_flow_is_unchanged(self):
        order = self._pos_order(self.anna, [(self._product('Native item', 100.0), 1, 0.0)])
        self.assertEqual(order.state, 'paid')
        self.assertEqual(len(order.payment_ids), 1)
        self.assertFalse(order.account_move, 'no invoice appears')

    def test_confirming_and_cancelling_a_sales_order_each_queue_one_event(self):
        product = self._product('Confirmed item', 500.0)
        order = self._sale_order(self.rep_user, [(product, 1, 500.0, 0.0, 0.0)])
        self.assertFalse(self._events(order))
        order.action_confirm()
        self.assertEqual(len(self._events(order)), 1)
        order._action_cancel()
        events = self._events(order)
        self.assertEqual(len(events), 2, 'cancellation is a second event of its own')
        self.assertEqual(len(set(events.mapped('event_key'))), 2)

    def test_posting_an_invoice_queues_one_event(self):
        product = self._product('Invoiced item', 300.0)
        order = self._sale_order(self.rep_user, [(product, 1, 300.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertEqual(len(self._events(invoice)), 1)

    def test_payment_state_change_key_carries_the_residual_in_cents(self):
        product = self._product('Paid item', 2000.0)
        order = self._sale_order(self.rep_user, [(product, 1, 2000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': 800.0})._create_payments()
        self.env.flush_all()
        keys = self._events(invoice).mapped('event_key')
        self.assertIn('account.move:%d:payment_changed:120000' % invoice.id, keys)

    def test_the_same_key_creates_no_second_row(self):
        partner = self._partner()
        self._record('probe_ok', partner)
        self._record('probe_ok', partner)
        events = self._events(partner)
        self.assertEqual(len(events), 1)
        self.assertEqual(events.event_key, 'res.partner:%d:probe_ok' % partner.id)
        self.assertEqual((events.state, events.event_date, events.company_id), ('pending', date(2026, 12, 2), self.company))

    def test_paid_amount_is_kept_on_the_event(self):
        partner = self._partner()
        self._record('probe_paid', partner, amount=800.0)
        self.assertEqual(self._events(partner).paid_amount, 800.0)

    def test_the_hook_issues_exactly_one_insert(self):
        """NFR-SAP-0001: the work added to the user's save is one INSERT; the rest is the background job."""
        partner = self._partner()
        inserts = []
        original = type(self.env.cr).execute

        def counting(cursor, query, *args, **kwargs):
            if 'INSERT INTO "incentive_source_event"' in str(query) or 'INSERT INTO incentive_source_event' in str(query):
                inserts.append(query)
            return original(cursor, query, *args, **kwargs)

        with patch.object(type(self.env.cr), 'execute', counting):
            self._record('probe_one_insert', partner)
        self.assertEqual(len(inserts), 1)

    def test_a_failing_event_insert_does_not_break_the_native_action(self):
        original = type(self.env.cr).execute

        def failing(cursor, query, *args, **kwargs):
            if 'incentive_source_event' in str(query) and 'INSERT' in str(query):
                raise RuntimeError('the event store is down')
            return original(cursor, query, *args, **kwargs)

        with patch.object(type(self.env.cr), 'execute', failing), mute_logger('odoo.addons.%s' % 'sales_and_pos_commission_first_end_to_end_slice'):
            order = self._pos_order(self.anna, [(self._product('Hook item', 100.0), 1, 0.0)])
        self.assertEqual(order.state, 'paid', 'checkout still completes')


@tagged('post_install', '-at_install')
class TestRunLoopAcceptance(EventCommon):
    """Requirements: FR-SAP-0039, NFR-SAP-0006. Scenario: SC-SAP-0039-1 (failure kept)."""

    def _handlers(self, **handlers):
        return patch.dict(service('engine.run').HANDLERS, handlers)

    def test_handler_success_marks_the_event_done(self):
        partner = self._partner()
        self._record('probe_ok', partner)
        with self._handlers(probe_ok=lambda *a, **k: None):
            self._run()
        event = self._events(partner)
        self.assertEqual(event.state, 'done')

    def test_a_raising_handler_fails_its_event_with_the_error_and_the_next_event_completes(self):
        bad, good = self._partner('Bad'), self._partner('Good')

        def boom(*args, **kwargs):
            raise ValueError('no rate for the plan currency')

        self._record('probe_bad', bad)
        self._record('probe_ok', good)
        with self._handlers(probe_bad=boom, probe_ok=lambda *a, **k: None), mute_logger('odoo.addons.%s' % 'sales_and_pos_commission_first_end_to_end_slice'):
            self._run()
        failed, done = self._events(bad), self._events(good)
        self.assertEqual(failed.state, 'failed')
        self.assertIn('no rate for the plan currency', failed.error)
        self.assertEqual(done.state, 'done')

    def test_failed_event_is_counted_in_attempts(self):
        partner = self._partner()
        self._record('probe_bad', partner)

        def boom(*args, **kwargs):
            raise ValueError('still failing')

        with self._handlers(probe_bad=boom), mute_logger('odoo.addons.%s' % 'sales_and_pos_commission_first_end_to_end_slice'):
            self._run()
        self.assertEqual(self._events(partner).attempts, 1)

    def test_unknown_event_type_stays_pending(self):
        partner = self._partner()
        self._record('probe_unknown', partner)
        self._run()
        self.assertEqual(self._events(partner).state, 'pending')

    def test_batch_limit_is_respected_and_the_rest_is_taken_next_time(self):
        partners = [self._partner('Batch %d' % i) for i in range(5)]
        for partner in partners:
            self._record('probe_ok', partner)
        with self._handlers(probe_ok=lambda *a, **k: None):
            service('engine.run').process_pending(self.env, self.company, limit=3)
            self.assertEqual(len(self._events(state='done').filtered(lambda e: e.event_type == 'probe_ok')), 3)
            service('engine.run').process_pending(self.env, self.company, limit=3)
        self.assertEqual(len(self._events(state='done').filtered(lambda e: e.event_type == 'probe_ok')), 5)

    def test_run_record_shows_done_failed_pending_counts_and_lag(self):
        ok, bad, unknown = self._partner('Ok'), self._partner('Bad'), self._partner('Unknown')
        self._record('probe_ok', ok)
        self._record('probe_bad', bad)
        self._record('probe_unknown', unknown)

        def boom(*args, **kwargs):
            raise ValueError('broken')

        with self._handlers(probe_ok=lambda *a, **k: None, probe_bad=boom), mute_logger('odoo.addons.%s' % 'sales_and_pos_commission_first_end_to_end_slice'):
            self._run()
        run = self.env['incentive.calculation.run'].search([('company_id', '=', self.company.id)], order='id desc', limit=1)
        self.assertTrue(run)
        self.assertEqual((run.done_count, run.failed_count), (1, 1))
        self.assertGreaterEqual(run.pending_count, 1)
        self.assertGreaterEqual(run.queue_lag_seconds, 0)
        self.assertTrue(run.started and run.finished)

    def test_retry_sets_a_failed_event_back_to_pending_for_admin_only(self):
        partner = self._partner()
        self._record('probe_bad', partner)

        def boom(*args, **kwargs):
            raise ValueError('broken')

        with self._handlers(probe_bad=boom), mute_logger('odoo.addons.%s' % 'sales_and_pos_commission_first_end_to_end_slice'):
            self._run()
        event = self._events(partner)
        with self.assertRaises(AccessError):
            event.with_user(self.reviewer).action_retry()
        event.with_user(self.adm).action_retry()
        self.assertEqual(event.state, 'pending')

    def test_admin_and_reviewer_read_events_but_a_cashier_does_not(self):
        partner = self._partner()
        self._record('probe_ok', partner)
        event = self._events(partner)
        for user in (self.adm, self.reviewer):
            self.assertEqual(event.with_user(user).event_type, 'probe_ok')
        with self.assertRaises(AccessError):
            event.with_user(self.cashier_user).read(['event_type'])

    def test_engine_cron_runs_every_five_minutes_as_a_technical_user(self):
        data = self.env['ir.model.data'].search([
            ('module', '=', 'sales_and_pos_commission_first_end_to_end_slice'),
            ('model', '=', 'ir.cron'), ('name', 'ilike', 'incentive_engine_run')])
        self.assertTrue(data, 'the engine cron is declared')
        cron = self.env['ir.cron'].browse(data[0].res_id)
        self.assertEqual((cron.interval_number, cron.interval_type), (5, 'minutes'))
        self.assertNotEqual(cron.user_id.id, SUPERUSER_ID)

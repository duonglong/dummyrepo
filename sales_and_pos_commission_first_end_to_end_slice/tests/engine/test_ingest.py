"""Own tests of the source event ingestion.

Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
"""
from datetime import date
import contextlib
from unittest.mock import patch

import psycopg2

from odoo import fields

from odoo.tests import tagged
from odoo.tools import mute_logger

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestIngest(M2Common):
    """Requirements: FR-SAP-0039."""

    def _events(self, record):
        return self.env['incentive.source.event'].search([
            ('res_model', '=', record._name), ('res_id', '=', record.id)])

    def test_key_suffix_ends_the_key(self):
        partner = self.env['res.partner'].create({'name': 'Suffix'})
        service('engine.ingest').record_event(
            self.env, 'payment_changed', partner, date(2026, 12, 2), key_suffix='120000')
        self.assertEqual(self._events(partner).event_key, 'res.partner:%d:payment_changed:120000' % partner.id)

    def test_refund_pos_order_is_queued_as_a_refund_event(self):
        product = self._product('Refunded item', 100.0)
        order = self._pos_order(self.anna, [(product, 1, 0.0)], refund=True)
        refund = order.lines.refund_orderline_ids.order_id
        self.assertTrue(refund)
        self.assertEqual(self._events(refund).event_key, 'pos.order:%d:pos_refund' % refund.id)

    def test_event_keeps_the_company_and_currency_of_the_document(self):
        order = self._pos_order(self.anna, [(self._product('Company item', 100.0), 1, 0.0)])
        event = self._events(order)
        self.assertEqual((event.company_id, event.currency_id), (order.company_id, order.currency_id))
        self.assertEqual(event.paid_amount, order.amount_paid)

    def test_a_missing_date_falls_back_to_today(self):
        partner = self.env['res.partner'].create({'name': 'No date'})
        with patch.object(fields.Date, 'today', return_value=date(2026, 12, 3)):
            service('engine.ingest').record_event(self.env, 'probe_nodate', partner, False)
        self.assertEqual(self._events(partner).event_date, date(2026, 12, 3))

    def test_an_occurrence_event_is_numbered_after_the_first(self):
        partner = self.env['res.partner'].create({'name': 'Occurrence'})
        for _ in range(3):
            service('engine.ingest').record_event(self.env, 'probe_again', partner, date(2026, 12, 2), occurrence=True)
        keys = self._events(partner).mapped('event_key')
        self.assertCountEqual(keys, ['res.partner:%d:probe_again%s' % (partner.id, suffix) for suffix in ('', ':1', ':2')])

    def test_a_reconfirmed_sales_order_queues_a_second_confirmation(self):
        order = self._sale_order(self.rep_user, [(self._product('Again item', 80.0), 1, 80.0, 0.0, 0.0)])
        order.action_confirm()
        order._action_cancel()
        order.action_draft()
        order.action_confirm()
        self.assertEqual(sorted(self._events(order).mapped('event_type')), ['so_cancelled', 'so_confirmed', 'so_confirmed'])

    def test_a_reposted_invoice_queues_a_second_event(self):
        order = self._sale_order(self.rep_user, [(self._product('Repost item', 90.0), 1, 90.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        invoice.button_draft()
        invoice.action_post()
        self.assertEqual(self._events(invoice).mapped('event_type'), ['inv_posted', 'inv_posted'])

    def _register(self, invoice, amount):
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': amount})._create_payments()
        self.env.flush_all()

    def test_a_second_partial_payment_queues_its_own_event(self):
        order = self._sale_order(self.rep_user, [(self._product('Instalment item', 2000.0), 1, 2000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self._register(invoice, 800.0)
        self._register(invoice, 500.0)
        keys = self._events(invoice).filtered(lambda e: e.event_type == 'payment_changed').mapped('event_key')
        self.assertCountEqual(keys, ['account.move:%d:payment_changed:%d' % (invoice.id, cents) for cents in (120000, 70000)])

    def test_a_payment_event_carries_the_amount_paid(self):
        order = self._sale_order(self.rep_user, [(self._product('Amount item', 1000.0), 1, 1000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        self._register(invoice, 400.0)
        event = self._events(invoice).filtered(lambda e: e.event_type == 'payment_changed')
        self.assertEqual(event.paid_amount, 400.0)

    def test_a_database_error_in_the_insert_leaves_the_transaction_usable(self):
        partner = self.env['res.partner'].create({'name': 'Broken insert'})
        with mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            service('engine.ingest').record_event(self.env, 'probe_bad_amount', partner, date(2026, 12, 2), paid_amount='x')
        self.env.cr.execute('SELECT 1')
        self.assertFalse(self._events(partner))

    def test_a_payment_redone_after_a_rollback_queues_its_event(self):
        order = self._sale_order(self.rep_user, [(self._product('Rollback item', 2000.0), 1, 2000.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        with contextlib.suppress(ValueError), self.env.cr.savepoint():
            self._register(invoice, 800.0)
            raise ValueError('rolled back')
        self._register(invoice, 800.0)
        keys = self._events(invoice).filtered(lambda e: e.event_type == 'payment_changed').mapped('event_key')
        self.assertEqual(keys, ['account.move:%d:payment_changed:120000' % invoice.id])

    def test_a_credit_note_that_reverses_an_invoice_queues_a_refund_event(self):
        order = self._sale_order(self.rep_user, [(self._product('Credit item', 300.0), 1, 300.0, 0.0, 0.0)], confirm=True)
        invoice = order._create_invoices()
        invoice.action_post()
        credit = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'journal_id': invoice.journal_id.id})\
            .refund_moves()['res_id']
        credit = self.env['account.move'].browse(credit)
        credit.action_post()
        self.assertEqual(self._events(credit).filtered(lambda e: e.event_type != 'payment_changed').mapped('event_type'), ['refund_posted'])

    def test_a_database_error_in_a_hook_body_reaches_the_native_caller(self):
        order = self._sale_order(self.rep_user, [(self._product('Dberr item', 50.0), 1, 50.0, 0.0, 0.0)])
        with patch.object(service('engine.ingest'), 'record_event', side_effect=psycopg2.Error('boom')), \
                self.assertRaises(psycopg2.Error):
            order.action_confirm()

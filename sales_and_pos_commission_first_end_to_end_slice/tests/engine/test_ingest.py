"""Own tests of the source event ingestion.

Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
"""
from datetime import date

from odoo.tests import tagged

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
        service('engine.ingest').record_event(self.env, 'probe_nodate', partner, False)
        self.assertTrue(self._events(partner).event_date)

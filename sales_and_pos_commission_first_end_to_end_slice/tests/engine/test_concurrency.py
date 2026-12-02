"""Own tests of the idempotence of the ledger.

Requirements: FR-SAP-0041, NFR-SAP-0003, BR-SAP-0002
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestLedgerConcurrency(M2Common):
    """Requirements: FR-SAP-0041, NFR-SAP-0003."""

    def _earning(self):
        self._periods()
        self._plan('cashier', [self._flat(10.0)], milestone='pos_paid', basis='order_amount', budget_amount=1000000.0)
        order = self._pos_order(self.anna, [(self._product('Idem item', 100.0), 1, 0.0)])
        self._process('pos_paid', order, '2026-12-02')
        return self._earnings(self.anna), order

    def test_a_key_taken_by_another_job_creates_nothing(self):
        """Requirements: NFR-SAP-0003: the other job commits between our look and our insert."""
        earning, _order = self._earning()
        sales = service('engine.sales')
        values = earning.copy_data({'earning_key': earning.earning_key})[0]
        values['earning_key'] = earning.earning_key
        with patch.object(type(earning), 'search_count', return_value=0):
            again = sales.create_once(self.env, self.env['incentive.earning'], 'earning_key', values)
        self.assertFalse(again)
        self.assertEqual(len(self._earnings(self.anna)), 1)

    def test_credit_is_unique_per_key_when_the_event_is_replayed(self):
        """Requirements: FR-SAP-0041."""
        _earning, order = self._earning()
        self.env.cr.execute("UPDATE incentive_source_event SET state = 'pending'")
        self._run()
        credits = self.env['incentive.credit'].search([('pos_order_id', '=', order.id)])
        self.assertEqual(len(credits), 1)
        self.assertEqual(credits.share_percent, 100.0)

    def test_failed_event_leaves_no_earning_and_keeps_the_error(self):
        """Requirements: FR-SAP-0039: a document that cannot be converted fails its event only."""
        self._periods()
        self._plan('cashier', [self._flat(10.0)], milestone='pos_paid', basis='order_amount', budget_amount=1000000.0)
        order = self._pos_order(self.anna, [(self._product('Fail item', 100.0), 1, 0.0)])
        with patch.object(service('engine.sales'), 'conversion_rate', side_effect=ValueError('rate lookup broke')), \
                mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            self._process('pos_paid', order, '2026-12-02')
        event = self.env['incentive.source.event'].search([('res_id', '=', order.id), ('res_model', '=', 'pos.order')])
        self.assertEqual(event.state, 'failed')
        self.assertIn('rate lookup broke', event.error)
        self.assertFalse(self._earnings(self.anna))

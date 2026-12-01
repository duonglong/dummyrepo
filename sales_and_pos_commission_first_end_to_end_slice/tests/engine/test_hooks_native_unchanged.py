"""Native flows are unchanged by the hooks.

Requirements: BR-SAP-0010, NFR-SAP-0001
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestHooksNativeUnchanged(M2Common):
    """Requirements: BR-SAP-0010, NFR-SAP-0001."""

    def _counts(self):
        return {model: self.env[model].search_count([]) for model in
                ('account.move', 'pos.payment', 'account.move.line', 'pos.order', 'sale.order')}

    def _pay(self, name):
        before = self._counts()
        order = self._pos_order(self.anna, [(self._product(name, 100.0), 1, 0.0)])
        after = self._counts()
        return order.state, {model: after[model] - before[model] for model in after}

    def test_pos_paid_flow_matches_a_run_without_the_hook(self):
        with patch.object(service('engine.ingest'), 'record_event'):
            without_hook = self._pay('Plain item')
        self.assertEqual(self._pay('Hooked item'), without_hook)

    def test_hook_failure_does_not_break_the_native_action(self):
        with patch.object(service('engine.ingest'), 'record_event', side_effect=RuntimeError('down')), \
                mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            state, _counts = self._pay('Failing hook item')
        self.assertEqual(state, 'paid')

    def test_sale_order_confirmation_survives_a_failing_hook(self):
        order = self._sale_order(self.rep_user, [(self._product('Sale item', 50.0), 1, 50.0, 0.0, 0.0)])
        with patch.object(service('engine.ingest'), 'record_event', side_effect=RuntimeError('down')), \
                mute_logger('odoo.addons.sales_and_pos_commission_first_end_to_end_slice'):
            order.action_confirm()
        self.assertEqual(order.state, 'sale')

"""Capture by precedence: the order of sources, the snapshot and idempotence.

Requirements: FR-SAP-0020
"""
from odoo.tests import tagged

from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestCapture(AttributionCommon):
    """Requirements: FR-SAP-0020."""

    def test_precedence_order_decides_between_salesperson_and_cashier(self):
        order = self._pos_order(self.anna, [(self._product('Prec item', 50.0), 1, 0.0)])
        version = self._pos_version('cashier', 'salesperson')
        self.assertEqual(self._capture(order, version).origin, 'cashier')

    def test_store_default_source_credits_nobody_without_a_default_employee(self):
        version = self._sales_version('store_default')
        order = self._order()
        self.assertFalse(self._capture(order, version))

    def test_snapshot_keeps_the_credit_when_the_salesperson_changes_later(self):
        version = self._sales_version()
        order = self._order(self.rep_user)
        self._capture(order, version)
        order.user_id = self.rep2_user
        self.assertEqual(self._shares(self._capture(order, version)), {self.ben: 100.0})

    def test_captured_line_cannot_be_edited_by_hand(self):
        version = self._sales_version()
        credit = self._capture(self._order(), version)
        with self.assertRaises(Exception):  # noqa: B017 - IncentiveRefusal is a UserError
            credit.write({'share_percent': 50.0})

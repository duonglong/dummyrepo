"""Capture by precedence: the order of sources, the snapshot and idempotence.

Requirements: FR-SAP-0020
"""
from odoo.tests import tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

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
        with self.assertRaises(IncentiveRefusal):
            credit.write({'share_percent': 50.0})

    def test_captured_credit_cannot_be_forged_with_a_plain_context_key(self):
        """Requirements: BR-SAP-0003. An RPC caller can send any plain context value."""
        order = self._order()
        forged = {'incentive_attribution_capture': True}
        with self.assertRaises(IncentiveRefusal):
            self.env['incentive.attribution'].with_user(self.adm).with_context(**forged).create({
                'state': 'captured', 'source_model': 'sale.order', 'source_id': order.id,
                'employee_id': self.ben.id, 'role_id': self._role('deal_owner').id, 'share_percent': 100.0,
                'version_id': self._sales_version().id})

    def test_captured_credit_cannot_be_deleted(self):
        """Requirements: BR-SAP-0003."""
        credit = self._capture(self._order(), self._sales_version())
        with self.assertRaises(IncentiveRefusal):
            credit.with_user(self.adm).unlink()
        self.assertTrue(credit.exists())

    def test_two_plan_versions_capture_the_same_line_split(self):
        """Requirements: FR-SAP-0022. The credit captured for one version is not read back as participants."""
        order = self._order()
        order.order_line.incentive_participant_ids = [self._participant(self.rep2_emp, 'deal_owner', 100.0)]
        first = self._capture(order, self._sales_version(line_level_split=True))
        second = self._capture(order, self._sales_version(line_level_split=True))
        self.assertEqual((len(first), len(second)), (1, 1))
        self.assertEqual(order.order_line.incentive_participant_ids.mapped('state'), ['participant'])

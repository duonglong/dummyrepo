"""Acceptance test of the recovery half of the recoverable draw (FR-SAP-0015), recorded under EMPTY-40.

Requirements: FR-SAP-0015
Scenario: SC-SAP-0015-1 (Recoverable draw: January pays 500.00, a balance of 200.00 is recovered from
February earnings). The January top-up is tested with EMPTY-35; the recovery balance model
(incentive.recovery) is built by EMPTY-40, so this half sits in a file of its own.
"""
from freezegun import freeze_time

from odoo.tests import tagged

from .common_engine import EngineCommon, service


@tagged('post_install', '-at_install')
class TestDrawRecoveryAcceptance(EngineCommon):

    def _order(self, price, day):
        product = self._product('Draw item %s' % price, price)
        order = self._pos_order(self.anna, [(product, 1, 0.0)], day=day)
        self._process('pos_paid', order, day)

    def test_top_up_is_kept_as_a_balance_and_recovered_from_february(self):
        self._periods()
        self._plan('cashier', [self._flat(3.0)], milestone='pos_paid', basis='order_amount',
                   guarantee_amount=500.0, guarantee_recoverable=True)
        self._order(10000.0, '2026-01-15')
        service('engine.run').final_calculation(self.env, self._period(2026, 1))
        recovery = self.env['incentive.recovery'].search([('employee_id', '=', self.anna.id)])
        self.assertEqual(recovery.total_amount, 200.0, 'a recoverable top-up is kept as a balance')
        with freeze_time('2026-02-20'):
            self._order(30000.0, '2026-02-15')      # 900.00 earned in February
            service('engine.run').final_calculation(self.env, self._period(2026, 2))
        recovery.invalidate_recordset()
        self.assertEqual(recovery.recovered_amount, 200.0, '200.00 recovered from February earnings')
        self.assertEqual(recovery.remaining_amount, 0.0)

    def test_non_recoverable_guarantee_is_never_recovered(self):
        self._periods()
        self._plan('cashier', [self._flat(3.0)], milestone='pos_paid', basis='order_amount',
                   guarantee_amount=500.0, guarantee_recoverable=False)
        self._order(10000.0, '2026-01-15')
        service('engine.run').final_calculation(self.env, self._period(2026, 1))
        self.assertFalse(self.env['incentive.recovery'].search([('employee_id', '=', self.anna.id)]))

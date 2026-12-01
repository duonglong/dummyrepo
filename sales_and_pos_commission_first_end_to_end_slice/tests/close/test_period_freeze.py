"""Period model guards, buttons and the detector registry.

Requirements: FR-SAP-0048
"""
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged

from ..common_m2 import M2Common, service


@tagged('post_install', '-at_install')
class TestPeriodFreeze(M2Common):
    """Requirements: FR-SAP-0048. Scenario: SC-SAP-0048-1."""

    def test_preview_counts_two_missing_attribution_anomalies(self):
        december = self._period(2026, 12)
        self._paid_pos_order_no_employee(day='2026-12-03')
        self._paid_pos_order_no_employee(day='2026-12-04')
        december.with_user(self.adm).action_preview()
        self.assertEqual(december.anomaly_count, 2)
        self.assertEqual(set(december.anomaly_ids.mapped('kind')), {'missing_attribution'})

    def test_buttons_preview_then_freeze(self):
        """The Form helper opens the period and the button methods run as the admin; pressing the buttons is
        left to the screen review, a reviewer is refused."""
        december = self._period(2026, 12)
        self._paid_pos_order_no_employee(day='2026-12-03')
        self.assertEqual(Form(december.with_user(self.adm)).state, 'open')
        december.with_user(self.adm).action_preview()
        self.assertEqual(december.anomaly_count, 1)
        with self.assertRaises(AccessError):
            december.with_user(self.reviewer).action_freeze()
        december.with_user(self.adm).action_freeze()
        self.assertEqual(december.state, 'frozen')
        self.assertTrue(december.frozen_on)

    def test_preview_of_a_frozen_period_is_refused(self):
        december = self._period(2026, 12)
        service('close.period').freeze(december)
        with self.assertRaises(UserError):
            service('close.period').preview(december)

    def test_registered_detector_adds_its_anomalies(self):
        december = self._period(2026, 12)
        period_module = service('close.period')

        def detector(period):
            return [{'kind': 'held', 'res_model': 'incentive.period', 'res_id': period.id, 'text': 'held'}]
        period_module.register_detector(detector)
        self.addCleanup(period_module.DETECTORS.remove, detector)
        period_module.preview(december)
        self.assertEqual(december.anomaly_ids.filtered(lambda a: a.kind == 'held').mapped('res_id'), [december.id])

    def test_state_cannot_be_written_directly(self):
        december = self._period(2026, 12)
        with self.assertRaises(UserError):
            december.write({'state': 'locked'})

    def test_new_period_cannot_start_frozen(self):
        with self.assertRaises(UserError):
            self.env['incentive.period'].create({
                'name': 'x', 'company_id': self.company.id, 'state': 'frozen',
                'date_from': date(2030, 1, 1), 'date_to': date(2030, 1, 31)})

    def test_frozen_period_keeps_its_dates_and_cannot_be_deleted(self):
        december = self._period(2026, 12)
        service('close.period').freeze(december)
        with self.assertRaises(UserError):
            december.write({'date_to': date(2026, 12, 30)})
        with self.assertRaises(UserError):
            december.unlink()

    def test_preview_of_a_locked_period_is_refused(self):
        december = self._period(2026, 12)
        self._lock(december)
        with self.assertRaises(UserError):
            service('close.period').preview(december)

    def test_client_cannot_forge_the_service_context_to_reopen_a_locked_period(self):
        """A context key sent by a client does not open the service door of write (review Q1)."""
        december = self._period(2026, 12)
        self._lock(december)
        forged = december.with_user(self.adm).with_context(incentive_period_state_service=True)
        with self.assertRaises(UserError):
            forged.write({'state': 'open'})
        with self.assertRaises(UserError):
            forged.write({'date_to': date(2026, 12, 30)})

    def test_period_must_be_one_whole_calendar_month(self):
        """Overlapping or partial periods are refused (review Q3)."""
        for first, last in ((date(2030, 1, 1), date(2030, 1, 15)), (date(2030, 1, 2), date(2030, 1, 31)),
                            (date(2030, 1, 1), date(2030, 2, 28))):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.env['incentive.period'].create({
                    'name': 'x', 'company_id': self.company.id, 'date_from': first, 'date_to': last})

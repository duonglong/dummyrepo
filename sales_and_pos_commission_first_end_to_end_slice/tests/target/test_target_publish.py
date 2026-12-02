"""Publishing and revising targets.

Requirements: FR-SAP-0004
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.target.publish import (
    TARGET_SERVICE_CONTEXT_KEY, TARGET_SERVICE_TOKEN,
)

from ..test_targets_acceptance import TargetCommon, service


@tagged('post_install', '-at_install')
class TestTargetPublish(TargetCommon):
    """Requirements: FR-SAP-0004."""

    def test_revise_returns_old_and_new_value(self):
        target = self._store_target()
        target.action_publish()
        result = service('target.publish').revise(target, 45000.0, date(2026, 12, 15), 'Store closed for works')
        self.assertEqual((result['old_value'], result['new_value']), (50000.0, 45000.0))
        self.assertEqual(result['revision'].revision_reason, 'Store closed for works')
        self.assertEqual(result['revision'].effective_date, date(2026, 12, 15))

    def test_publishing_the_revision_supersedes_version_one(self):
        target = self._store_target()
        target.action_publish()
        revision = service('target.publish').revise(target, 45000.0, date(2026, 12, 15), 'Works')['revision']
        revision.action_publish()
        self.assertEqual((target.state, revision.state, revision.version_no), ('superseded', 'published', 2))
        with self.assertRaises(IncentiveRefusal):
            target.write({'target_amount': 1.0})

    def test_revision_without_reason_cannot_be_published(self):
        target = self._store_target()
        target.action_publish()
        revision = service('target.publish').revise(target, 45000.0, date(2026, 12, 15), 'Works')['revision']
        revision.with_context(**{TARGET_SERVICE_CONTEXT_KEY: TARGET_SERVICE_TOKEN}).write({'revision_reason': False})
        with self.assertRaises(IncentiveRefusal):
            revision.action_publish()

    def test_only_the_published_version_can_be_revised_once(self):
        target = self._store_target()
        with self.assertRaises(IncentiveRefusal):
            service('target.publish').revise(target, 1.0, date(2026, 12, 15), 'x')
        target.action_publish()
        service('target.publish').revise(target, 45000.0, date(2026, 12, 15), 'Works')
        with self.assertRaises(IncentiveRefusal):
            service('target.publish').revise(target, 44000.0, date(2026, 12, 16), 'Again')

    def test_publish_twice_is_refused(self):
        target = self._store_target()
        target.action_publish()
        with self.assertRaises(UserError):
            target.action_publish()

    def test_revise_dialog(self):
        """Form fills and saves the dialog; the Revise button itself stays for the screen review."""
        target = self._store_target()
        target.action_publish()
        action = target.with_user(self.adm).action_revise()
        form = Form(self.env['incentive.target.revise.wizard'].with_user(self.adm).with_context(**action['context']))
        form.new_value = 45000.0
        form.effective_date = date(2026, 12, 15)
        form.reason = 'Store closed for works'
        result = form.save().action_revise()
        revision = self.env['incentive.target'].browse(result['res_id'])
        self.assertEqual((revision.version_no, revision.target_amount, revision.state), (2, 45000.0, 'draft'))

    def test_publish_is_written_to_the_audit_trail(self):
        target = self._store_target()
        target.action_publish()
        self.assertTrue(self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.target'), ('res_id', '=', target.id), ('action', '=', 'target_changed')]))

    def test_a_forged_service_key_does_not_unlock_a_published_version(self):
        """Requirements: FR-SAP-0004."""
        target = self._store_target()
        target.action_publish()
        forged = target.with_context(incentive_target_service=True)
        with self.assertRaises(IncentiveRefusal):
            forged.write({'state': 'draft'})
        with self.assertRaises(IncentiveRefusal):
            forged.env['incentive.target'].create({
                'name': 'Forged', 'company_id': self.company.id, 'level': 'company', 'measure': 'amount',
                'date_from': date(2026, 12, 1), 'date_to': date(2026, 12, 31), 'target_amount': 1.0,
                'state': 'published', 'approver_id': self.env.user.id})

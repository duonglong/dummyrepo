"""Acceptance tests of T-001 (module skeleton and technical user).

Requirements: NFR-OA2-0004, NFR-OA2-0005.
"""
from odoo import SUPERUSER_ID
from odoo.modules.module import get_manifest
from odoo.tests import TransactionCase, tagged

HUB = 'omnichannel_sales_and_pos_management_hub_3'


@tagged('post_install', '-at_install')
class TestSkeletonAcceptance(TransactionCase):
    """Requirements: NFR-OA2-0004, NFR-OA2-0005."""

    def _robot(self):
        return self.env.ref('osa3_automation.user_automation')

    def test_manifest_depends_only_hub(self):
        """Requirements: NFR-OA2-0005. The manifest depends on the hub alone."""
        manifest = get_manifest('osa3_automation')
        self.assertEqual(list(manifest.get('depends')), [HUB])

    def test_technical_user_exists_active_not_superuser(self):
        """Requirements: NFR-OA2-0004. A dedicated, active, non-superuser account."""
        robot = self._robot()
        self.assertTrue(robot.active)
        self.assertNotEqual(robot.id, SUPERUSER_ID)
        self.assertEqual(robot.login, 'osa3_automation_robot')

    def test_technical_user_has_no_password(self):
        """Requirements: NFR-OA2-0004. The technical user cannot log in."""
        robot = self._robot()
        self.env.flush_all()
        self.env.cr.execute("SELECT password FROM res_users WHERE id = %s", [robot.id])
        self.assertFalse(self.env.cr.fetchone()[0])

    def test_technical_user_rights(self):
        """Requirements: NFR-OA2-0004. Manager, account read-only and stock user; never admin."""
        robot = self._robot()
        self.assertTrue(robot.has_group(f'{HUB}.group_osa3_manager'))
        self.assertTrue(robot.has_group('account.group_account_readonly'))
        self.assertTrue(robot.has_group('stock.group_stock_user'))
        self.assertFalse(robot.has_group('base.group_system'))

    def test_technical_user_in_every_company(self):
        """Requirements: NFR-OA2-0004. company_ids holds all companies at install."""
        companies = self.env['res.company'].sudo().search([])
        self.assertTrue(companies)
        self.assertLessEqual(set(companies.ids), set(self._robot().company_ids.ids))

    def test_new_company_joins_technical_user(self):
        """Requirements: NFR-OA2-0004. A company created later joins the technical user."""
        beta = self.env['res.company'].create({'name': 'Beta Co'})
        self.assertIn(beta, self._robot().company_ids)

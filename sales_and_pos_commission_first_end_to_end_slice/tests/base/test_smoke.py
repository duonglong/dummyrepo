from odoo.tests import tagged

from ..common import GROUPS, M, IncentiveCommon


@tagged('post_install', '-at_install')
class TestSmoke(IncentiveCommon):
    """Requirements: FR-SAP-0063. The module is installed with its menu and its eight groups."""

    def test_root_menu_and_eight_groups_exist(self):
        self.assertTrue(self.env.ref('%s.menu_incentive_root' % M))
        for group in GROUPS:
            self.assertTrue(self.env.ref('%s.group_incentive_%s' % (M, group)), group)
        self.assertEqual(len(GROUPS), 8)

    def test_common_fixture_has_two_companies_and_portal_user(self):
        self.assertNotEqual(self.company_a, self.company_b)
        self.assertTrue(self.portal_user.share)

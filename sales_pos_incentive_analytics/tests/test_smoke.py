from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestSmoke(TransactionCase):

    def test_module_installed(self):
        """Requirements: NFR-SAP3-0005. The module is installed with its Dashboards and Analysis menus."""
        module = self.env['ir.module.module'].search([('name', '=', 'sales_pos_incentive_analytics')])
        self.assertEqual(module.state, 'installed')
        for xml_id in ('menu_incentive_dashboards', 'menu_incentive_analysis'):
            menu = self.env.ref('sales_pos_incentive_analytics.' + xml_id)
            self.assertEqual(menu.parent_id.name, 'Incentives')
        names = self.env.ref('sales_pos_incentive_analytics.menu_incentive_dashboards') | self.env.ref(
            'sales_pos_incentive_analytics.menu_incentive_analysis')
        self.assertEqual(sorted(names.mapped('name')), ['Analysis', 'Dashboards'])

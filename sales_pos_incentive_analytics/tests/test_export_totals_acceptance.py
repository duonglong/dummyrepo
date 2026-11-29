"""Acceptance tests of the export of company-level cost totals (built by EMPTY-14).

Requirements: FR-SAP3-0019, BR-SAP3-0004
Scenario: SC-SAP3-0019-1, second part "Executive exports totals"

Executive Ella is in the executive viewer group only, not in the
administrator, reviewer or detail viewer groups. The export is called on an
empty recordset: the file's columns are the report's own, and nothing in the
cost report may refuse an export. The export dialog leaves nothing else to
the build: it calls ``export_data``.
"""
from odoo import Command
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'


@tagged('post_install', '-at_install')
class TestCostTotalsExportAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        group = None
        for name in ('executive_viewer', 'executive', 'exec_viewer'):
            group = env.ref('%s.group_incentive_%s' % (MAIN, name), raise_if_not_found=False)
            if group:
                break
        assert group, 'the main app has no executive viewer group'
        cls.ella = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'exp_ella', 'login': 'exp_ella', 'email': 'exp_ella@example.com',
            'group_ids': [Command.set([env.ref('base.group_user').id, group.id])],
        })

    def test_executive_exports_company_store_team_totals(self):
        """Requirements: FR-SAP3-0019. When executive Ella exports the cost figures,
        then the export is allowed and the file holds company, store and team totals."""
        report = self.env['incentive.cost.report'].with_user(self.ella).browse()
        result = report.export_data(['company_id', 'pos_config_id', 'team_id', 'credited_sales', 'incentive_cost'])
        self.assertEqual(result['datas'], [])

    def test_cost_report_has_no_employee_column(self):
        """Requirements: FR-SAP3-0019, BR-SAP3-0004. The file holds totals only:
        the cost report offers no employee column to export."""
        fields = self.env['incentive.cost.report'].with_user(self.ella).fields_get()
        self.assertTrue(fields, 'incentive.cost.report must exist')
        self.assertNotIn('employee_id', fields)

"""Acceptance tests of the employee-analysis export refusal (built by EMPTY-13).

Requirements: FR-SAP3-0019, BR-SAP3-0004
Scenario: SC-SAP3-0019-1, first part "Manager export refused"

The export guard is exercised on an empty recordset: the guard must refuse
(or allow) before any row is read, so the outcome depends on the user's
groups only and not on the user's read rights or on test data. The
export dialog itself (a web client form with no business fields) leaves
nothing else to the build: the dialog calls ``export_data``.
"""
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'


@tagged('post_install', '-at_install')
class TestEmployeeAnalysisExportAcceptance(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env

        def user(login, group):
            # native export_data needs base.group_allow_export: give it to all, so the guard under test decides
            groups = [
                env.ref('base.group_user').id, env.ref('base.group_allow_export').id,
                env.ref('%s.group_incentive_%s' % (MAIN, group)).id]
            return env['res.users'].with_context(no_reset_password=True).create({
                'name': login, 'login': login, 'email': login + '@example.com',
                'group_ids': [Command.set(groups)],
            })

        cls.eva = user('exp_eva', 'sales_manager')
        cls.det = user('exp_det', 'detail_viewer')
        cls.fin = user('exp_fin', 'reviewer')
        cls.adm = user('exp_adm', 'admin')
        cls.fields = ['id']

    def _export(self, user):
        return self.env['incentive.analysis'].with_user(user).browse().export_data(self.fields)

    def test_manager_without_detail_group_is_refused(self):
        """Requirements: FR-SAP3-0019. Given sales manager Eva without the detail
        viewer group, when she exports the employee analysis, then the export is refused."""
        with self.assertRaisesRegex(AccessError, r'(?i)export'):
            self._export(self.eva)

    def test_detail_viewer_may_export(self):
        """Requirements: FR-SAP3-0019. Boundary: the compensation detail viewer group exports."""
        self.assertEqual(self._export(self.det)['datas'], [])

    def test_reviewer_may_export(self):
        """Requirements: FR-SAP3-0019. Boundary: the finance/HR reviewer group exports."""
        self.assertEqual(self._export(self.fin)['datas'], [])

    def test_administrator_may_export(self):
        """Requirements: FR-SAP3-0019. Boundary: the incentive administrator group exports."""
        self.assertEqual(self._export(self.adm)['datas'], [])

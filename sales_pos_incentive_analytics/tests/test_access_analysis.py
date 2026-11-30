"""Access to the incentive analysis (EMPTY-13).

Requirements: FR-SAP3-0017, BR-SAP3-0004
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_buckets import MAIN, AnalysisFixture


@tagged('post_install', '-at_install')
class TestAccessAnalysis(AnalysisFixture):

    def test_reviewer_of_one_company(self):
        """Requirements: FR-SAP3-0017. Earnings in companies A and B: a reviewer allowed only in A reads only A."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.carl, 70.0, 'earned')
        rows = self._read(self.fin_eu, [('amount_earned', '!=', 0)])
        self.assertEqual((rows.company_id, sum(rows.mapped('amount_earned'))), (self.company_eu, 100.0))

    def test_cashier_reads_only_her_rows(self):
        """Requirements: FR-SAP3-0017, BR-SAP3-0004. Cashier Anna reads only her own rows."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.bob, 80.0, 'earned')
        anna = self._incentive_user('an13_anna', 'cashier', self.company_eu, employee=self.anna)
        self.assertEqual(self._read(anna).employee_id, self.anna)

    def test_executive_without_detail_group_refused(self):
        """Requirements: BR-SAP3-0004. An executive viewer without the compensation detail viewer group is refused."""
        self._earning(self.anna, 100.0, 'earned')
        exe = self._incentive_user('an13_exe', 'executive', self.company_eu)
        with self.assertRaises(AccessError):
            self._read(exe)

    def test_executive_with_detail_group_reads_company(self):
        """Requirements: BR-SAP3-0004. An executive who also holds the detail viewer group reads through it."""
        self._earning(self.anna, 100.0, 'earned')
        exe = self._incentive_user('an13_exe2', 'executive', self.company_eu)
        exe.group_ids = [(4, self.env.ref('%s.group_incentive_detail_viewer' % MAIN).id)]
        self.assertEqual(self._read(exe).employee_id, self.anna)

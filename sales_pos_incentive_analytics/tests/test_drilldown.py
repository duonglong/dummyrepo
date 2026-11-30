"""Drill-down of the incentive analysis (EMPTY-13).

Requirements: FR-SAP3-0003, FR-SAP3-0017
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_buckets import AnalysisFixture


@tagged('post_install', '-at_install')
class TestDrilldown(AnalysisFixture):

    def test_listed_rows_sum_to_the_cell(self):
        """Requirements: FR-SAP3-0003. Approved 650.00 for December: the listed earnings and
        adjustments sum to 650.00 and each row opens its source record."""
        earning = self._earning(self.anna, 400.0, 'approved')
        self._earning(self.bob, 150.0, 'approved')
        self._adjustment(earning, 100.0, 'approved')
        domain = [('period_id.name', '=', 'December 2026'), ('company_id', '=', self.company_eu.id)]
        figure = self._sums(self.fin_eu, domain)['amount_approved']
        rows = self._read(self.fin_eu, domain + [('amount_approved', '!=', 0)])
        self.assertEqual((figure, sum(rows.mapped('amount_approved'))), (650.0, 650.0))
        for row in rows:
            action = row.action_open_source()
            self.assertEqual((action['res_model'], action['res_id']), (row.source_model, row.source_id))

    def test_supervisor_sees_only_her_store(self):
        """Requirements: FR-SAP3-0017. Supervisor Sam assigned to Downtown lists only Downtown earnings."""
        dora = self.env['hr.employee'].create({'name': 'Dora', 'company_id': self.env.company.id})
        self._earning(dora, 300.0, 'earned', store=self.downtown)
        self._earning(dora, 200.0, 'earned', store=self.uptown)
        sam = self._incentive_user('an13_sam', 'supervisor', self.env.company, stores=self.downtown)
        rows = self._read(sam, [('amount_earned', '!=', 0)])
        self.assertEqual((sum(rows.mapped('amount_earned')), rows.pos_config_id), (300.0, self.downtown))

    def test_open_source_refused_without_read_right(self):
        """Requirements: FR-SAP3-0003. The button reads the source record as the user: a source the
        user may not read is refused."""
        self._earning(self.anna, 100.0, 'earned')
        row = self._read(self.adm, [('amount_earned', '!=', 0)])
        stranger = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'an13 stranger', 'login': 'an13_stranger', 'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            row.with_user(stranger).action_open_source()

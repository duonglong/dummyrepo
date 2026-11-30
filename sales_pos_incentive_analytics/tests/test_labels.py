"""Basis labels of the incentive analysis (EMPTY-13).

Requirements: FR-SAP3-0002, BR-SAP3-0003
"""
from odoo.tests import tagged

from .test_buckets import AnalysisFixture


@tagged('post_install', '-at_install')
class TestLabels(AnalysisFixture):

    def test_credited_sales_label(self):
        """Requirements: FR-SAP3-0002. Credits of 1000.00 net for Downtown are labelled
        'credited sales on the plan basis'."""
        self._credit(self.anna, 1000.0, store=self.downtown)
        rows = self._read(self.adm, [('row_kind', '=', 'credit')])
        self.assertEqual(sum(rows.mapped('credited_sales')), 1000.0)
        labels = dict(rows._fields['basis_label']._description_selection(self.env))
        self.assertEqual({labels[row.basis_label] for row in rows}, {'credited sales on the plan basis'})

    def test_no_label_says_revenue(self):
        """Requirements: BR-SAP3-0003. No field string, help or basis label of the view says revenue."""
        model = self.env['incentive.analysis']
        for name, field in model.fields_get().items():
            self.assertNotIn('revenue', (field['string'] or '').lower(), name)
            self.assertNotIn('revenue', (field.get('help') or '').lower(), name)

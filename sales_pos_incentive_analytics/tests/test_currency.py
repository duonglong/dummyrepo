"""Currency of the incentive analysis (EMPTY-13).

Requirements: FR-SAP3-0018
"""
from odoo.tests import tagged

from .test_buckets import AnalysisFixture


@tagged('post_install', '-at_install')
class TestCurrency(AnalysisFixture):

    def test_company_total_in_company_currency(self):
        """Requirements: FR-SAP3-0018. Company EUR, a USD earning of 100.00 dated 2026-12-02 (stored rate
        0.92, so EUR 108.70) and a EUR earning of 50.00 total 158.70 EUR; the plan-currency amount stays
        per row. The earlier answer follows Odoo's stored rate, so the example's 142.00 is 158.70."""
        self._earning(self.anna, 100.0, 'earned', currency=self.usd)
        self._earning(self.anna, 50.0, 'earned', currency=self.eur)
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertAlmostEqual(sums['amount_earned'], 158.70, places=2)
        usd_row = self._read(self.adm, [('currency_id', '=', self.usd.id), ('amount_earned', '!=', 0)])
        self.assertEqual((usd_row.amount, usd_row.company_currency_id), (100.0, self.eur))

    def test_labels_name_the_currency(self):
        """Requirements: FR-SAP3-0018. The money columns name the company currency; the plan amount names the plan currency."""
        fields = self.env['incentive.analysis'].fields_get(['amount_earned', 'amount'])
        self.assertIn('company currency', fields['amount_earned']['string'].lower())
        self.assertIn('plan currency', fields['amount']['string'].lower())

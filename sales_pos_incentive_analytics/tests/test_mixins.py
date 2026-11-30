from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import SQL

from odoo.addons.sales_pos_incentive_analytics.services import sql as sql_services

from .common import AnalyticsCase


class _StubTable:
    """Stand-in for the TableSQL of a view: a column is a column of the alias ``v``."""

    def __getitem__(self, name):
        return SQL("v.%s", SQL.identifier(name))

    def __init__(self, model=None):
        self._model = model

    def _with_model(self, model):
        return self


@tagged('post_install', '-at_install')
class TestMixins(AnalyticsCase):

    def _convert(self, amount, currency, company, day):
        query = SQL(
            "SELECT %(value)s FROM (SELECT %(amount)s::numeric AS amount, %(currency)s AS currency_id, "
            "%(company)s AS company_id, %(day)s::date AS day) v %(joins)s",
            **{
                'amount': amount, 'currency': currency.id, 'company': company.id, 'day': day,
                'value': sql_services.to_company(SQL("v.amount")),
                'joins': sql_services.rate_joins(SQL("v.currency_id"), SQL("v.company_id"), SQL("v.day")),
            })
        self.env.cr.execute(query)
        return float(self.env.cr.fetchone()[0])

    def test_to_company(self):
        """Requirements: FR-SAP3-0018. USD at the stored rate 0.92 gives 108.70 EUR (rate direction
        follows Odoo's storage), EUR stays 50.00, and the rate of the date applies."""
        usd = self._convert(100, self.usd, self.company_eu, '2026-12-02')
        eur = self._convert(50, self.eur, self.company_eu, '2026-12-02')
        self.assertEqual(usd, 108.70)
        self.assertEqual(eur, 50.00)
        self.assertEqual(usd + eur, 158.70)
        self.assertEqual(self._convert(100, self.usd, self.company_eu, '2026-11-30'), 125.00)
        self.assertEqual(self._convert(100, self.usd, self.company_us, '2026-12-02'), 100.00)

    def _native(self, amount, currency, company, day):
        day = fields.Date.to_date(day)
        return float(currency._convert(amount, company.currency_id, company.root_id, day))

    def test_to_company_follows_native_lookup(self):
        """Requirements: FR-SAP3-0018. The SQL rate equals res.currency._convert for a branch company,
        a company whose own rates start after the shared ones, and a rate's own day."""
        branch = self.env['res.company'].create({
            'name': 'Analytics EU branch', 'currency_id': self.eur.id, 'parent_id': self.company_eu.id})
        late = self.env['res.company'].create({'name': 'Analytics late', 'currency_id': self.eur.id})
        Rate = self.env['res.currency.rate']
        Rate.create({'currency_id': self.usd.id, 'company_id': False, 'name': '2026-02-01', 'rate': 0.5})
        Rate.create({'currency_id': self.usd.id, 'company_id': late.id, 'name': '2026-06-01', 'rate': 0.7})
        Rate.create({'currency_id': self.eur.id, 'company_id': late.id, 'name': '2026-06-01', 'rate': 1.0})
        cases = (
            (branch, '2026-12-02'), (branch, '2026-11-30'), (branch, '2026-12-01'),
            (self.company_eu, '2026-12-01'), (self.company_eu, '2026-01-01'),
            (late, '2026-01-15'), (late, '2026-03-01'), (late, '2026-06-01'), (late, '2026-06-02'),
        )
        for company, day in cases:
            self.assertEqual(
                self._convert(100, self.usd, company, day), self._native(100, self.usd, company, day),
                (company.name, day))

    def test_bucket_case(self):
        """Requirements: BR-SAP3-0002. Each amount lands in exactly one bucket column."""
        columns = sql_services.bucket_case(SQL("v.state"), 'earning', SQL("v.amount"), SQL("v.batch_id"))
        rows = {}
        for state, batch in (('earned', None), ('approved', None), ('approved', 7), ('reversed', None), ('exported', 7)):
            select = SQL(", ").join(SQL("%s AS %s", sql, SQL.identifier(name)) for name, sql in columns.items())
            self.env.cr.execute(SQL("SELECT %s FROM (SELECT %s AS state, %s::int AS batch_id, 10 AS amount) v", select, state, batch))
            rows[(state, batch)] = {key: float(value) for key, value in self.env.cr.dictfetchone().items() if value}
        self.assertEqual(rows[('earned', None)], {'amount_earned': 10, 'amount_cost': 10, 'amount_liability': 10})
        self.assertEqual(rows[('approved', 7)], {'amount_approved': 10, 'amount_cost': 10})
        self.assertEqual(rows[('reversed', None)], {})
        self.assertEqual(rows[('exported', 7)], {'amount_exported': 10, 'amount_cost': 10})
        with self.assertRaises(ValueError):
            sql_services.bucket_case(SQL("v.state"), 'unknown')

    def _ratio(self, field, numerator, denominator):
        model = self.env['incentive.ratio.mixin']
        expression = model._read_group_select(_StubTable(), field + ':sum')
        self.env.cr.execute(SQL(
            "SELECT %s FROM (VALUES (%s::numeric, %s::numeric, %s::numeric)) v(amount_cost, credited_sales, credited_margin)",
            expression, numerator, denominator, denominator))
        value = self.env.cr.fetchone()[0]
        return None if value is None else float(value)

    def test_ratio_null(self):
        """Requirements: FR-SAP3-0011. Ratio of sums; NULL (not 0, no error) when the denominator is 0."""
        self.assertIsNone(self._ratio('cost_to_sales', 1500, 0))
        self.assertEqual(self._ratio('cost_to_sales', 1500, 50000), 3.00)
        self.assertEqual(self._ratio('cost_to_margin', 1500, 20000), 7.50)

    def test_ratio_native_checks(self):
        """Requirements: FR-SAP3-0011. Another aggregate of a ratio field stays native; an unknown field is refused."""
        model = self.env['incentive.ratio.mixin']
        table = _StubTable(model)
        native = model._read_group_select(table, 'cost_to_sales:max')
        self.assertIn('MAX', str(native).upper())
        self.assertNotIn('NULLIF', str(native).upper())
        with self.assertRaises(ValueError):
            model._read_group_select(table, 'unknown_field:sum')

    def test_export_guard(self):
        """Requirements: FR-SAP3-0019, BR-SAP3-0004. Only ADM, FIN and DET export; MGR is refused."""
        model = self.env['incentive.employee.export.mixin']
        with self.assertRaisesRegex(AccessError, r'(?i)export'):
            model.with_user(self.users['MGR']).browse().export_data(['id'])
        for code in ('DET', 'FIN', 'ADM'):
            self.assertEqual(model.with_user(self.users[code]).browse().export_data(['id'])['datas'], [])
        for code in ('DET', 'FIN', 'ADM'):
            self.assertTrue(model.with_user(self.users[code])._can_export_employee_data(), code)
        for code in ('MGR', 'EXE', 'CSH', 'REP', 'SUP', 'PRT'):
            self.assertFalse(model.with_user(self.users[code])._can_export_employee_data(), code)

    def test_readonly(self):
        """Requirements: BR-SAP3-0001. create, write and unlink on a read-only report raise."""
        model = self.env['incentive.readonly.mixin']
        with self.assertRaises(UserError):
            model.create({})
        with self.assertRaises(UserError):
            model.browse().write({})
        with self.assertRaises(UserError):
            model.browse().unlink()

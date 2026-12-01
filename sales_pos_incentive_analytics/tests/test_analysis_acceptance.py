"""Acceptance tests of the employee-level incentive analysis (built by EMPTY-13).

Requirements: BR-SAP3-0002, BR-SAP3-0003, BR-SAP3-0004, FR-SAP3-0001, FR-SAP3-0002,
FR-SAP3-0003, FR-SAP3-0017, FR-SAP3-0018
Scenarios: SC-SAP3-0001-1, SC-SAP3-0002-1, SC-SAP3-0003-1, SC-SAP3-0017-1, SC-SAP3-0018-1

The spec names no form or dialog for these reads, so each test reads the view
the way a pivot or list does (``read_group`` / ``search``) as the user of the
scenario; the screen layout is left to the build. The main app's records are
created through the registry with the field names of the main app's data model
(DESIGN, "Data Model"). A drill-down test lists the rows the pivot cell sums.
"""
import itertools
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import AnalyticsCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
DEC = date(2026, 12, 2)
BUCKETS = (
    'amount_estimated', 'amount_pending', 'amount_earned', 'amount_held',
    'amount_approved', 'amount_exported', 'amount_reconciled',
)
_KEY = itertools.count(1)


def _group(env, *names):
    for name in names:
        group = env.ref('%s.group_incentive_%s' % (MAIN, name), raise_if_not_found=False)
        if group:
            return group
    raise AssertionError('the main app has no group among %s' % (names,))


@tagged('post_install', '-at_install')
class TestAnalysisAcceptance(AnalyticsCase):

    @classmethod
    def _new(cls, model, company, **vals):
        return cls.env[model].with_company(company).sudo().create(dict(vals, company_id=company.id))

    @classmethod
    def _user(cls, login, group, companies, employee=None, stores=None):
        user = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'company_id': companies[0].id, 'company_ids': [Command.set(companies.ids)],
            'group_ids': [Command.set([cls.env.ref('base.group_user').id, _group(cls.env, *group).id])],
        })
        if employee:
            user.incentive_employee_id = employee
            employee.user_id = user
        if stores:
            user.incentive_pos_config_ids = stores
        return user

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        both = cls.company_eu | cls.company_us
        cls.downtown = env['pos.config'].create({'name': 'Downtown', 'company_id': env.company.id})
        cls.uptown = env['pos.config'].create({'name': 'Uptown', 'company_id': env.company.id})
        cls.phones = env['product.category'].create({'name': 'Phones'})
        cls.anna = env['hr.employee'].create({'name': 'Anna', 'company_id': cls.company_eu.id})
        cls.bob = env['hr.employee'].create({'name': 'Bob', 'company_id': cls.company_eu.id})
        cls.carl = env['hr.employee'].create({'name': 'Carl', 'company_id': cls.company_us.id})
        cls.adm = cls._user('an_adm', ('admin',), both)
        cls.fin_eu = cls._user('an_fin', ('reviewer',), cls.company_eu)
        cls.anna_user = cls._user('an_anna', ('cashier',), cls.company_eu, employee=cls.anna)
        cls.sam = cls._user('an_sam', ('supervisor',), env.company, stores=cls.downtown)

    def setUp(self):
        super().setUp()
        # every test is rolled back: ids cached by an earlier test no longer exist
        self.graph = {}

    # ----- fixtures of the main app's records --------------------------------

    def _graph(self, company, currency):
        key = (company.id, currency.id)
        if key not in self.graph:
            plan = self._new('incentive.plan', company, name='Plan %s' % currency.name, currency_id=currency.id)
            version = self._new('incentive.plan.version', company, plan_id=plan.id)
            rule = self._new('incentive.rule', company, version_id=version.id, name='Rule')
            period = self._new(
                'incentive.period', company, name='December 2026',
                date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))
            self.graph[key] = {
                'plan_id': plan.id, 'version_id': version.id, 'rule_id': rule.id, 'period_id': period.id,
                'currency_id': currency.id, 'date': DEC,
            }
        return dict(self.graph[key])

    def _earning(self, employee, amount, state, company=None, currency=None, store=None, **vals):
        company = company or employee.company_id
        base = self._graph(company, currency or company.currency_id)
        base.update(vals, employee_id=employee.id, amount=amount, state=state, earning_key='e%d' % next(_KEY))
        if store:
            base['pos_config_id'] = store.id
        return self._new('incentive.earning', company, **base)

    def _adjustment(self, earning, amount, state, reason='manual_recognition', **vals):
        base = self._graph(earning.company_id, earning.currency_id)
        base.update(vals, original_earning_id=earning.id, employee_id=earning.employee_id.id, amount=amount,
                    state=state,
                    reason_code_id=self.env.ref('%s.reason_%s' % (MAIN, reason)).id)
        base.pop('rule_id'), base.pop('plan_id'), base.pop('version_id')
        return self._new('incentive.earning.adjustment', earning.company_id, **base)

    def _estimate(self, employee, amount, **vals):
        base = self._graph(employee.company_id, employee.company_id.currency_id)
        base.update(vals, employee_id=employee.id, amount=amount)
        base.pop('period_id')
        return self._new('incentive.estimate', employee.company_id, **base)

    def _credit(self, employee, net, store=None, **vals):
        base = self._graph(employee.company_id, employee.company_id.currency_id)
        base.update(vals, employee_id=employee.id, net_amount=net, credit_key='c%d' % next(_KEY))
        base.pop('rule_id')
        if store:
            base['pos_config_id'] = store.id
        return self._new('incentive.credit', employee.company_id, **base)

    def _sums(self, user, domain, names=BUCKETS):
        rows = self.env['incentive.analysis'].with_user(user).read_group(domain, [], ['%s:sum' % n for n in names])
        return {name: (value or 0.0) for name, value in zip(names, rows[0] if rows else ())}

    def _label(self, row):
        selection = self.env['incentive.analysis'].fields_get(['basis_label'])['basis_label']['selection']
        return dict(selection)[row.basis_label]

    # ----- SC-SAP3-0001-1 ----------------------------------------------------

    def _anna_buckets(self):
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.anna, 50.0, 'approved')
        self._earning(self.anna, 30.0, 'exported')
        self._estimate(self.anna, 20.0)
        reversed_earning = self._earning(self.anna, 40.0, 'reversed')
        self._adjustment(reversed_earning, -40.0, 'approved', reason='return_reversal')

    def test_amounts_by_bucket(self):
        """Requirements: FR-SAP3-0001, BR-SAP3-0002. Scenario "Amounts by bucket": earned 100.00,
        approved 50.00, exported 30.00, an estimate of 20.00 and a 40.00 earning reversed by a
        -40.00 reversal show estimated 20.00, earned 100.00, approved 50.00, exported 30.00 and
        nothing for the reversed earning."""
        self._anna_buckets()
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertEqual(sums, {
            'amount_estimated': 20.0, 'amount_pending': 0.0, 'amount_earned': 100.0, 'amount_held': 0.0,
            'amount_approved': 50.0, 'amount_exported': 30.0, 'amount_reconciled': 0.0,
        })

    def test_each_amount_sits_in_one_bucket(self):
        """Requirements: BR-SAP3-0002. Each row carries its amount in exactly one bucket column."""
        self._anna_buckets()
        rows = self.env['incentive.analysis'].with_user(self.adm).search([
            ('employee_id', '=', self.anna.id), ('row_kind', '!=', 'credit')])
        self.assertEqual(len(rows), 4, 'earned, approved, exported and the estimate only')
        for row in rows:
            self.assertEqual(sum(1 for name in BUCKETS if row[name]), 1, row.row_kind)

    def test_refused_adjustment_in_no_bucket(self):
        """Requirements: FR-SAP3-0001. Scenario "Refused adjustment left out": a manual adjustment
        of +25.00 in state refused is in no bucket."""
        earning = self._earning(self.anna, 100.0, 'earned')
        self._adjustment(earning, 25.0, 'refused')
        self._adjustment(earning, 5.0, 'cancelled')
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertEqual(sum(sums.values()), 100.0)
        self.assertEqual(sums['amount_earned'], 100.0)

    def test_adjustment_counts_in_its_own_state_bucket(self):
        """Requirements: FR-SAP3-0001. An approved manual adjustment of +25.00 counts as approved."""
        earning = self._earning(self.anna, 100.0, 'earned')
        self._adjustment(earning, 25.0, 'approved')
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertEqual((sums['amount_earned'], sums['amount_approved']), (100.0, 25.0))

    # ----- SC-SAP3-0002-1 ----------------------------------------------------

    def test_credited_sales_label_is_not_revenue(self):
        """Requirements: FR-SAP3-0002, BR-SAP3-0003. Scenario "Credited sales are not revenue":
        credits of 1000.00 net for Downtown show 1000.00 labelled 'credited sales on the plan
        basis'; nothing is labelled revenue."""
        self._credit(self.anna, 1000.0, store=self.downtown)
        rows = self.env['incentive.analysis'].with_user(self.adm).search([
            ('employee_id', '=', self.anna.id), ('row_kind', '=', 'credit')])
        self.assertEqual(sum(rows.mapped('credited_sales')), 1000.0)
        self.assertEqual({self._label(row) for row in rows}, {'credited sales on the plan basis'})

    def test_basis_label_offers_the_nine_labels_and_no_revenue(self):
        """Requirements: FR-SAP3-0002, BR-SAP3-0003. The label filter holds the nine basis labels
        of FR-SAP3-0002 and no field string or label says revenue."""
        fields = self.env['incentive.analysis'].fields_get()
        labels = {label.lower() for _key, label in fields['basis_label']['selection']}
        self.assertEqual(labels, {
            'incentive amount in plan currency', 'incentive amount in company currency',
            'credited sales on the plan basis', 'credited margin', 'collected cash from invoice payments',
            'target value', 'attainment percent', 'forecast (run rate)',
            'forecast (run rate plus weighted quotations)',
        })
        for name, field in fields.items():
            self.assertNotIn('revenue', (field['string'] or '').lower(), name)

    # ----- SC-SAP3-0003-1 ----------------------------------------------------

    def test_drilldown_rows_sum_to_the_figure(self):
        """Requirements: FR-SAP3-0003. Scenario "Drill-down sums to figure": the figure approved
        650.00 for December lists earnings and adjustments that sum to 650.00 and each row names
        the source record it opens."""
        earning = self._earning(self.anna, 400.0, 'approved')
        self._earning(self.bob, 150.0, 'approved')
        self._adjustment(earning, 100.0, 'approved')
        domain = [('period_id.name', '=', 'December 2026'), ('company_id', '=', self.company_eu.id)]
        figure = self._sums(self.fin_eu, domain)['amount_approved']
        rows = self.env['incentive.analysis'].with_user(self.fin_eu).search(domain + [('amount_approved', '!=', 0)])
        self.assertEqual(figure, 650.0)
        self.assertEqual(sum(rows.mapped('amount_approved')), 650.0)
        self.assertEqual(set(rows.mapped('row_kind')), {'earning', 'adjustment'})
        for row in rows:
            self.assertTrue(self.env[row.source_model].browse(row.source_id).exists(), row.source_model)

    def test_drilldown_respects_scope(self):
        """Requirements: FR-SAP3-0003, FR-SAP3-0017. Scenario "Drill-down respects scope":
        supervisor Sam assigned to Downtown sees earned 300.00 and only Downtown earnings are listed."""
        dora = self.env['hr.employee'].create({'name': 'Dora', 'company_id': self.env.company.id})
        eli = self.env['hr.employee'].create({'name': 'Eli', 'company_id': self.env.company.id})
        self._earning(dora, 300.0, 'earned', store=self.downtown)
        self._earning(eli, 200.0, 'earned', store=self.uptown)
        rows = self.env['incentive.analysis'].with_user(self.sam).search([('amount_earned', '!=', 0)])
        self.assertEqual(sum(rows.mapped('amount_earned')), 300.0)
        self.assertEqual(rows.pos_config_id, self.downtown)

    # ----- SC-SAP3-0017-1 ----------------------------------------------------

    def test_other_company_hidden(self):
        """Requirements: FR-SAP3-0017. Scenario "Other company hidden": earnings in companies A and B;
        a reviewer allowed only in A reads only company A figures."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.carl, 70.0, 'earned')
        rows = self.env['incentive.analysis'].with_user(self.fin_eu).search([('amount_earned', '!=', 0)])
        self.assertEqual(rows.company_id, self.company_eu)
        self.assertEqual(sum(rows.mapped('amount_earned')), 100.0)
        both = self.env['incentive.analysis'].with_user(self.adm).with_context(
            allowed_company_ids=(self.company_eu | self.company_us).ids)
        self.assertEqual(both.search([('amount_earned', '!=', 0)]).company_id, self.company_eu | self.company_us)

    def test_cashier_reads_only_her_rows(self):
        """Requirements: FR-SAP3-0017, BR-SAP3-0004. Scenario "Cashier reads analysis": cashier Anna
        reading the employee analysis gets only her own rows."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.bob, 80.0, 'earned')
        rows = self.env['incentive.analysis'].with_user(self.anna_user).search([])
        self.assertTrue(rows)
        self.assertEqual(rows.employee_id, self.anna)

    def test_executive_without_detail_group_refused(self):
        """Requirements: BR-SAP3-0004. An executive viewer without the compensation detail viewer
        group is refused the employee analysis."""
        self._earning(self.anna, 100.0, 'earned')
        exe = self._user('an_exe', ('executive', 'executive_viewer'), self.company_eu)
        with self.assertRaises(AccessError):
            self.env['incentive.analysis'].with_user(exe).search([])

    # ----- SC-SAP3-0018-1 ----------------------------------------------------

    def test_company_total_in_company_currency(self):
        """Requirements: FR-SAP3-0018. Scenario "Company total in company currency": company
        currency EUR, a USD earning of 100.00 dated 2026-12-02 and a EUR earning of 50.00 total
        in EUR at Odoo's rate of that date. Odoo stores the rate as USD per EUR (0.92), so USD 100.00
        is EUR 108.70 and the total is 158.70 (the earlier answer correcting the 142.00 of the example)."""
        self._earning(self.anna, 100.0, 'earned', currency=self.usd)
        self._earning(self.anna, 50.0, 'earned', currency=self.eur)
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertAlmostEqual(sums['amount_earned'], 158.70, places=2)
        field = self.env['incentive.analysis'].fields_get(['amount_earned'])['amount_earned']
        self.assertIn('company currency', field['string'].lower())

    def test_plan_currency_amount_is_per_row(self):
        """Requirements: FR-SAP3-0018. The plan-currency amount stays in the plan currency per row
        (USD 100.00) beside the company-currency columns."""
        self._earning(self.anna, 100.0, 'earned', currency=self.usd)
        row = self.env['incentive.analysis'].with_user(self.adm).search([
            ('employee_id', '=', self.anna.id), ('amount_earned', '!=', 0)])
        self.assertEqual((row.amount, row.currency_id), (100.0, self.usd))
        self.assertEqual(row.company_currency_id, self.eur)

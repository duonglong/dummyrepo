"""Acceptance tests of the attainment report and its forecast (built by EMPTY-15).

Requirements: BR-SAP3-0004, FR-SAP3-0010, FR-SAP3-0014, FR-SAP3-0017
Scenarios: SC-SAP3-0010-1, SC-SAP3-0014-1 (and the scope and export parts of FR-SAP3-0017 / BR-SAP3-0004)

The spec names no form or dialog, so each test reads the report the way its pivot and list do
(``read_group`` / ``search``) as the user of the scenario. The forecast is worked out from
today's date in the database, so the assignments are dated relative to today. Main-app
records are created through the registry with the field names of the main app's data model.
"""
import itertools
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import AnalyticsCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
_KEY = itertools.count(1)


def _group(env, *names):
    for name in names:
        group = env.ref('%s.group_incentive_%s' % (MAIN, name), raise_if_not_found=False)
        if group:
            return group
    raise AssertionError('the main app has no group among %s' % (names,))


@tagged('post_install', '-at_install')
class TestAttainmentAcceptance(AnalyticsCase):

    @classmethod
    def _new(cls, model, company=None, **vals):
        company = company or cls.env.company
        return cls.env[model].with_company(company).sudo().create(dict(vals, company_id=company.id))

    @classmethod
    def _user(cls, login, group, employee=None, stores=None):
        user = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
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
        cls.today = fields.Date.context_today(env['res.users'])
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        cls.uptown = env['pos.config'].create({'name': 'Uptown'})
        cls.phones = env['product.category'].create({'name': 'Phones'})
        cls.anna = env['hr.employee'].create({'name': 'Anna'})
        cls.bob = env['hr.employee'].create({'name': 'Bob'})
        cls.adm = cls._user('att_adm', ('admin',))
        cls.det = cls._user('att_det', ('detail_viewer',))
        cls.eva = cls._user('att_eva', ('sales_manager',))
        cls.anna_user = cls._user('att_anna', ('cashier',), employee=cls.anna)
        cls.sam = cls._user('att_sam', ('supervisor',), stores=cls.downtown)
        cls.graph = {}

    def _graph(self, company, currency, weight=50.0):
        key = (company.id, currency.id)
        if key not in self.graph:
            plan = self._new('incentive.plan', company, name='Plan', currency_id=currency.id)
            version = self._new(
                'incentive.plan.version', company, plan_id=plan.id, forecast_quote_weight_percent=weight)
            self.graph[key] = {'plan_id': plan.id, 'version_id': version.id, 'currency_id': currency.id}
        return dict(self.graph[key])

    def _assignment(self, employee, start, end, target=10000.0, actual=0.0, store=None, categ=None,
                    company=None, currency=None, **vals):
        """A target assignment (amount measure, store level) with its credits adding up to ``actual``."""
        company = company or self.env.company
        base = self._graph(company, currency or company.currency_id)
        target_rec = self._new(
            'incentive.target', company, name='Target', measure='amount', level='store',
            currency_id=base['currency_id'], pos_config_id=store.id if store else False,
            product_categ_id=categ.id if categ else False, target_amount=target)
        assignment = self._new(
            'incentive.target.assignment', company, target_id=target_rec.id, employee_id=employee.id,
            date_from=start, date_to=end, target_amount=target,
            pos_config_id=store.id if store else False, product_categ_id=categ.id if categ else False, **vals)
        if actual:
            self._new(
                'incentive.credit', company, employee_id=employee.id, net_amount=actual, date=start,
                credit_key='c%d' % next(_KEY), pos_config_id=store.id if store else False,
                product_categ_id=categ.id if categ else False, **base)
        return assignment

    def _row(self, assignment, user=None):
        return self.env['incentive.attainment.report'].with_user(user or self.adm).search(
            [('assignment_id', '=', assignment.id)])

    def _quotation(self, assignee_user, amount, day, company=None, currency=None):
        company = company or self.env.company
        partner = self.env['res.partner'].create({'name': 'Quote customer %d' % next(_KEY)})
        product = self.env['product.product'].create({'name': 'Quoted', 'list_price': amount, 'taxes_id': False})
        pricelist = self.env['product.pricelist'].create({
            'name': 'PL %d' % next(_KEY), 'currency_id': (currency or company.currency_id).id})
        return self.env['sale.order'].with_company(company).sudo().create({
            'partner_id': partner.id, 'user_id': assignee_user.id, 'company_id': company.id,
            'pricelist_id': pricelist.id, 'state': 'draft', 'date_order': day,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': 1, 'price_unit': amount,
                                            'tax_ids': [Command.clear()]})],
        })

    # ----- SC-SAP3-0010-1 ----------------------------------------------------

    def test_attainment_by_category(self):
        """Requirements: FR-SAP3-0010. Scenario "Attainment by category": a December target of 2000.00
        for category Phones at Downtown and credited Phones sales of 1500.00, grouped by category,
        show target 2000.00, actual 1500.00, variance -500.00 and 75.00%."""
        start = self.today - timedelta(days=10)
        assignment = self._assignment(
            self.anna, start, start + timedelta(days=29), target=2000.0, actual=1500.0,
            store=self.downtown, categ=self.phones)
        rows = self.env['incentive.attainment.report'].with_user(self.adm).read_group(
            [('assignment_id', '=', assignment.id)], ['product_categ_id'],
            ['target_value:sum', 'actual_value:sum', 'variance:sum', 'attained_percent:sum'])
        self.assertEqual(len(rows), 1)
        categ, target, actual, variance, percent = rows[0]
        self.assertEqual(categ, self.phones.id)
        self.assertEqual((target, actual, variance), (2000.0, 1500.0, -500.0))
        self.assertAlmostEqual(percent, 75.0, places=2)

    def test_credits_of_another_level_do_not_count(self):
        """Requirements: FR-SAP3-0010. Targets set at one level are compared only with credits of the
        same level: Uptown credits do not count towards a Downtown target."""
        start = self.today - timedelta(days=10)
        assignment = self._assignment(self.anna, start, start + timedelta(days=29), target=2000.0,
                                      actual=1500.0, store=self.downtown)
        self._new('incentive.credit', employee_id=self.anna.id, net_amount=900.0, date=start,
                  credit_key='c%d' % next(_KEY), pos_config_id=self.uptown.id, **self._graph(
                      self.env.company, self.env.company.currency_id))
        self.assertEqual(self._row(assignment).actual_value, 1500.0)

    # ----- SC-SAP3-0014-1 ----------------------------------------------------

    def test_run_rate_forecast(self):
        """Requirements: FR-SAP3-0014. Scenario "Run-rate forecast": 10 of 30 days passed with actual
        4000.00 against 10000.00 and no quotations forecast 12000.00, 120%, labelled 'run rate'."""
        start = self.today - timedelta(days=10)
        row = self._row(self._assignment(self.anna, start, start + timedelta(days=29), actual=4000.0))
        self.assertEqual(row.forecast_method, 'run_rate')
        self.assertAlmostEqual(row.forecast_value, 12000.0, places=2)
        self.assertAlmostEqual(row.forecast_percent, 120.0, places=2)
        self.assertTrue(row.is_open)

    def test_weighted_quotations_forecast(self):
        """Requirements: FR-SAP3-0014. Scenario "Weighted quotations": the same and an open quotation
        of 2000.00 by the assignee with forecast weight 50% forecast 13000.00 labelled
        'run rate plus weighted quotations'."""
        start = self.today - timedelta(days=10)
        assignment = self._assignment(self.anna, start, start + timedelta(days=29), actual=4000.0)
        self._quotation(self.anna_user, 2000.0, fields.Datetime.now())
        row = self._row(assignment)
        self.assertEqual(row.forecast_method, 'run_rate_quotes')
        self.assertAlmostEqual(row.forecast_value, 13000.0, places=2)
        self.assertAlmostEqual(row.weighted_quotations, 1000.0, places=2)

    def test_other_users_quotation_does_not_count(self):
        """Requirements: FR-SAP3-0014. A quotation of another salesperson, or one already confirmed,
        is left out of the assignee's forecast."""
        start = self.today - timedelta(days=10)
        assignment = self._assignment(self.anna, start, start + timedelta(days=29), actual=4000.0)
        self._quotation(self.adm, 2000.0, fields.Datetime.now())
        confirmed = self._quotation(self.anna_user, 2000.0, fields.Datetime.now())
        confirmed.state = 'sale'
        row = self._row(assignment)
        self.assertEqual(row.forecast_method, 'run_rate')
        self.assertAlmostEqual(row.forecast_value, 12000.0, places=2)

    def test_first_day_is_not_enough_data(self):
        """Requirements: FR-SAP3-0014. Scenario "First day": no completed day in the period shows
        'not enough data' and no forecast figure."""
        row = self._row(self._assignment(self.anna, self.today, self.today + timedelta(days=29), actual=500.0))
        self.assertEqual(row.forecast_method, 'not_enough_data')
        self.assertFalse(row.forecast_value)

    def test_ended_period_is_closed(self):
        """Requirements: FR-SAP3-0014. An ended period is labelled 'closed' and its forecast is its actual."""
        end = self.today - timedelta(days=1)
        row = self._row(self._assignment(self.anna, end - timedelta(days=29), end, actual=4000.0))
        self.assertEqual(row.forecast_method, 'closed')
        self.assertAlmostEqual(row.forecast_value, 4000.0, places=2)
        self.assertFalse(row.is_open)

    def test_foreign_currency_quotation_converted_at_its_order_date(self):
        """Requirements: FR-SAP3-0014. A USD quotation of 2000.00 is converted at the rate of its order
        date: with the stored rate 0.5 USD per EUR it is EUR 4000.00, weighted 50% = 2000.00."""
        company = self.env['res.company'].create({'name': 'Forecast EU', 'currency_id': self.eur.id})
        for currency, rate in ((self.eur, 1.0), (self.usd, 0.5)):
            self.env['res.currency.rate'].create({
                'currency_id': currency.id, 'company_id': company.id, 'name': '2000-01-01', 'rate': rate})
        employee = self.env['hr.employee'].create({'name': 'Euro Bob', 'company_id': company.id})
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'att_eur', 'login': 'att_eur', 'email': 'att_eur@example.com',
            'company_id': company.id, 'company_ids': [Command.set(company.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id, _group(self.env, 'admin').id])],
        })
        employee.user_id = user
        start = self.today - timedelta(days=10)
        assignment = self._assignment(
            employee, start, start + timedelta(days=29), actual=4000.0, company=company, currency=self.eur)
        self._quotation(user, 2000.0, fields.Datetime.now(), company=company, currency=self.usd)
        row = self._row(assignment, user=user)
        self.assertAlmostEqual(row.forecast_value, 14000.0, places=2)

    # ----- scope and export (FR-SAP3-0017, BR-SAP3-0004) ---------------------

    def test_cashier_reads_only_her_attainment(self):
        """Requirements: FR-SAP3-0017. A cashier reads only her own attainment rows."""
        start = self.today - timedelta(days=10)
        mine = self._assignment(self.anna, start, start + timedelta(days=29), actual=100.0)
        self._assignment(self.bob, start, start + timedelta(days=29), actual=100.0)
        rows = self.env['incentive.attainment.report'].with_user(self.anna_user).search([])
        self.assertEqual(rows.assignment_id, mine)

    def test_supervisor_reads_only_assigned_stores(self):
        """Requirements: FR-SAP3-0017. A supervisor reads the attainment of the stores assigned to
        him only."""
        start = self.today - timedelta(days=10)
        down = self._assignment(self.bob, start, start + timedelta(days=29), actual=100.0, store=self.downtown)
        self._assignment(self.bob, start, start + timedelta(days=29), actual=100.0, store=self.uptown)
        rows = self.env['incentive.attainment.report'].with_user(self.sam).search([])
        self.assertEqual(rows.assignment_id, down)

    def test_manager_export_refused_and_detail_viewer_allowed(self):
        """Requirements: BR-SAP3-0004. A sales manager without the detail viewer group exporting the
        attainment report is refused; a compensation detail viewer exports."""
        report = self.env['incentive.attainment.report']
        with self.assertRaisesRegex(AccessError, r'(?i)export'):
            report.with_user(self.eva).browse().export_data(['id'])
        self.assertEqual(report.with_user(self.det).browse().export_data(['id'])['datas'], [])

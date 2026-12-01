"""Acceptance tests of the cost report and the executive dashboard (built by EMPTY-14).

Requirements: BR-SAP3-0004, FR-SAP3-0004, FR-SAP3-0002, FR-SAP3-0011, FR-SAP3-0013, FR-SAP3-0020
Scenarios: SC-SAP3-0004-1, SC-SAP3-0011-1, SC-SAP3-0013-1, SC-SAP3-0002-1 (executive part),
SC-SAP3-0018-1 (executive part)

The spec names no form or dialog, so each test reads the report the way the dashboard's
pivot does (``read_group``) as executive Ella, who holds the executive viewer group only.
The export refusal and the totals-only export are tested in the locked EMPTY-14 export file.
The screen layout of the dashboard (graph, pivot) is left to the build; the menu and the
empty-state text are checked through the menu and the action.
"""
import itertools
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import AnalyticsCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
DEC = date(2026, 12, 2)
_KEY = itertools.count(1)


def _group(env, *names):
    for name in names:
        group = env.ref('%s.group_incentive_%s' % (MAIN, name), raise_if_not_found=False)
        if group:
            return group
    raise AssertionError('the main app has no group among %s' % (names,))


@tagged('post_install', '-at_install')
class TestCostReportAcceptance(AnalyticsCase):

    @classmethod
    def _new(cls, model, **vals):
        return cls.env[model].sudo().create(dict(vals, company_id=cls.env.company.id))

    @classmethod
    def _user(cls, login, group):
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'group_ids': [Command.set([cls.env.ref('base.group_user').id, _group(cls.env, *group).id])],
        })

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.currency = env.company.currency_id
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        cls.uptown = env['pos.config'].create({'name': 'Uptown'})
        cls.anna = env['hr.employee'].create({'name': 'Anna'})
        plan = cls._new('incentive.plan', name='Plan', currency_id=cls.currency.id)
        version = cls._new('incentive.plan.version', plan_id=plan.id)
        cls.rule = cls._new('incentive.rule', version_id=version.id, name='Rule')
        cls.period = cls._new(
            'incentive.period', name='December 2026', date_from=date(2026, 12, 1), date_to=date(2026, 12, 31))
        cls.base = {
            'plan_id': plan.id, 'version_id': version.id, 'currency_id': cls.currency.id,
            'employee_id': cls.anna.id, 'date': DEC,
        }
        cls.ella = cls._user('cost_ella', ('executive', 'executive_viewer'))
        cls.csh = cls._user('cost_csh', ('cashier',))

    def _earning(self, store, amount, state='earned'):
        return self._new(
            'incentive.earning', **dict(
                self.base, rule_id=self.rule.id, period_id=self.period.id, pos_config_id=store.id,
                amount=amount, state=state, earning_key='k%d' % next(_KEY)))

    def _credit(self, store, net, margin=0.0, day=DEC):
        return self._new(
            'incentive.credit', **dict(
                self.base, period_id=self.period.id, pos_config_id=store.id, net_amount=net,
                margin_amount=margin, date=day, credit_key='c%d' % next(_KEY)))

    def _read(self, store, *aggregates, user=None):
        """The cost report grouped by store, as the pivot reads it; returns the aggregates of the store."""
        report = self.env['incentive.cost.report'].with_user(user or self.ella)
        rows = report.read_group(
            [('pos_config_id', '=', store.id), ('date', '>=', '2026-12-01'), ('date', '<=', '2026-12-31')],
            ['pos_config_id'], ['%s:sum' % name for name in aggregates])
        self.assertEqual(len(rows), 1)
        return dict(zip(aggregates, rows[0][1:]))

    # ----- SC-SAP3-0004-1 ----------------------------------------------------

    def test_cost_ratios_of_sums(self):
        """Requirements: FR-SAP3-0004, FR-SAP3-0011. Scenario "Ratios": December credited sales
        50000.00, credited margin 20000.00 and incentive cost 1500.00 for Downtown give cost-to-sales
        3.00% and cost-to-margin 7.50% to executive Ella, worked out from the sums of two credits
        and two earnings (never an average of row ratios)."""
        self._credit(self.downtown, 30000.0, 5000.0)
        self._credit(self.downtown, 20000.0, 15000.0)
        self._earning(self.downtown, 1000.0)
        self._earning(self.downtown, 500.0, state='approved')
        got = self._read(self.downtown, 'credited_sales', 'credited_margin', 'cost_to_sales', 'cost_to_margin')
        self.assertEqual(got['credited_sales'], 50000.0)
        self.assertEqual(got['credited_margin'], 20000.0)
        self.assertAlmostEqual(got['cost_to_sales'], 3.00, places=2)
        self.assertAlmostEqual(got['cost_to_margin'], 7.50, places=2)

    def test_executive_figures_carry_their_basis_label(self):
        """Requirements: FR-SAP3-0002, FR-SAP3-0004. Scenario "Credited sales are not revenue" on
        the executive dashboard: credits of 1000.00 net are labelled 'credited sales on the plan
        basis'; no label or field string says revenue."""
        self._credit(self.downtown, 1000.0)
        report = self.env['incentive.cost.report'].with_user(self.ella)
        fields = report.fields_get()
        selection = dict(fields['basis_label']['selection'])
        rows = report.search([('pos_config_id', '=', self.downtown.id), ('row_kind', '=', 'credit')])
        self.assertEqual({selection[row.basis_label] for row in rows}, {'credited sales on the plan basis'})
        for name, field in fields.items():
            self.assertNotIn('revenue', (field['string'] or '').lower(), name)
        self.assertNotIn('revenue', ' '.join(selection.values()).lower())

    def test_no_employee_grouping_and_analysis_refused(self):
        """Requirements: FR-SAP3-0004, BR-SAP3-0004. Scenario "No employee detail": Ella has no
        compensation detail viewer group; the cost report offers no employee field to group by and
        reading the employee analysis is refused."""
        self.assertTrue(self.env['incentive.cost.report'].with_user(self.ella).fields_get())
        for name, field in self.env['incentive.cost.report'].with_user(self.ella).fields_get().items():
            self.assertNotIn('employee', name)
            self.assertNotEqual(field.get('relation'), 'hr.employee')
        with self.assertRaises(AccessError):
            self.env['incentive.analysis'].with_user(self.ella).search([])

    def test_company_total_in_company_currency(self):
        """Requirements: FR-SAP3-0018. Scenario "Company total in company currency" on the executive
        dashboard: a USD earning of 100.00 dated 2026-12-02 and an earning in the company currency
        of 50.00 total 50.00 plus the USD amount at Odoo's rate of that date (rate stored as USD per
        unit of company currency)."""
        eu = self.company_eu
        plan = self.env['incentive.plan'].sudo().create({
            'name': 'USD plan', 'currency_id': self.usd.id, 'company_id': eu.id})
        version = self.env['incentive.plan.version'].sudo().create({'plan_id': plan.id, 'company_id': eu.id})
        rule = self.env['incentive.rule'].sudo().create({'version_id': version.id, 'name': 'R', 'company_id': eu.id})
        period = self.env['incentive.period'].sudo().create({
            'name': 'EU December 2026', 'date_from': date(2026, 12, 1), 'date_to': date(2026, 12, 31),
            'company_id': eu.id})
        employee = self.env['hr.employee'].create({'name': 'Euro Anna', 'company_id': eu.id})
        for currency, amount, p in ((self.usd, 100.0, plan), (self.eur, 50.0, plan)):
            self.env['incentive.earning'].sudo().create({
                'plan_id': p.id, 'version_id': version.id, 'rule_id': rule.id, 'period_id': period.id,
                'company_id': eu.id, 'employee_id': employee.id, 'amount': amount,
                'currency_id': currency.id, 'state': 'earned', 'date': DEC, 'earning_key': 'u%d' % next(_KEY)})
        ella = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'eu_ella', 'login': 'eu_ella', 'email': 'eu_ella@example.com',
            'company_id': eu.id, 'company_ids': [Command.set(eu.ids)],
            'group_ids': [Command.set([self.env.ref('base.group_user').id, _group(self.env, 'executive', 'executive_viewer').id])],
        })
        rows = self.env['incentive.cost.report'].with_user(ella).read_group(
            [('company_id', '=', eu.id)], [], ['amount_earned:sum'])
        self.assertAlmostEqual(rows[0][0], 158.70, places=2)

    # ----- SC-SAP3-0011-1 ----------------------------------------------------

    def _hours(self, store, hours):
        return self._new(
            'incentive.pool.member', plan_id=self.base['plan_id'], employee_id=self.anna.id,
            pos_config_id=store.id, period_id=self.period.id, hours=hours, is_confirmed=True)

    def test_average_earning_per_eligible_hour(self):
        """Requirements: FR-SAP3-0011. Scenario "Per hour": store pool earnings of 1000.00 and 200
        confirmed hours give an average per eligible hour of 5.00."""
        self._earning(self.downtown, 1000.0)
        self._hours(self.downtown, 200.0)
        got = self._read(self.downtown, 'cost_per_hour')
        self.assertAlmostEqual(got['cost_per_hour'], 5.00, places=2)

    def test_no_confirmed_hours_leaves_per_hour_empty(self):
        """Requirements: FR-SAP3-0011. Scenario "No hours": a store with no confirmed hours shows
        an empty per-hour figure, not zero and not an error."""
        self._earning(self.uptown, 1000.0)
        got = self._read(self.uptown, 'cost_per_hour')
        self.assertIsNone(got['cost_per_hour'])

    # ----- SC-SAP3-0013-1 ----------------------------------------------------

    def test_incentive_return_with_assumption(self):
        """Requirements: FR-SAP3-0013. Scenario "Return with assumption": credited margin 20000.00 and
        incentive cost 1500.00 give an incentive return of 12.33 times, with the assumption text
        (all margin counted as incentive-driven, last year is the baseline) in the field's help."""
        self._credit(self.downtown, 50000.0, 20000.0)
        self._earning(self.downtown, 1500.0)
        got = self._read(self.downtown, 'incentive_return')
        self.assertAlmostEqual(got['incentive_return'], 12.33, delta=0.01)
        help_text = self.env['incentive.cost.report'].fields_get(['incentive_return'])['incentive_return']['help']
        for phrase in ('margin', 'last year', 'baseline'):
            self.assertIn(phrase, help_text.lower())

    def test_incremental_sales_against_last_year(self):
        """Requirements: FR-SAP3-0013. Credited sales of 50000.00 in December 2026 against 30000.00 in
        December 2025 for the same store give incremental sales of 20000.00."""
        self._credit(self.downtown, 50000.0, 0.0)
        self._credit(self.downtown, 30000.0, 0.0, day=date(2025, 12, 2))
        got = self._read(self.downtown, 'incremental_sales')
        self.assertAlmostEqual(got['incremental_sales'], 20000.0, places=2)

    def test_no_baseline_gives_no_incremental_figure(self):
        """Requirements: FR-SAP3-0013. Scenario "No baseline": no credits a year earlier for the scope
        shows no incremental sales figure and the reason 'no baseline' is given."""
        self._credit(self.uptown, 50000.0, 0.0)
        got = self._read(self.uptown, 'incremental_sales')
        self.assertIsNone(got['incremental_sales'])
        help_text = self.env['incentive.cost.report'].fields_get(['incremental_sales'])['incremental_sales']['help']
        self.assertIn('no baseline', help_text.lower())

    # ----- dashboard and menu ------------------------------------------------

    def _executive_menus(self):
        actions = self.env['ir.actions.act_window'].sudo().search([('res_model', '=', 'incentive.cost.report')])
        menus = self.env['ir.ui.menu'].sudo().search([('action', 'in', ['ir.actions.act_window,%d' % a.id for a in actions])])
        self.assertTrue(menus, 'the Executive menu must open the cost report')
        return menus, actions

    def test_executive_menu_visible_to_executive_hidden_from_cashier(self):
        """Requirements: FR-SAP3-0004. The menu Executive is visible to the executive viewer and
        hidden from the cashier."""
        menus, _actions = self._executive_menus()
        visible_exe = self.env['ir.ui.menu'].with_user(self.ella)._visible_menu_ids()
        visible_csh = self.env['ir.ui.menu'].with_user(self.csh)._visible_menu_ids()
        self.assertTrue(set(menus.ids) & set(visible_exe))
        self.assertFalse(set(menus.ids) & set(visible_csh))

    def test_empty_dashboard_names_its_feeding_records(self):
        """Requirements: FR-SAP3-0020. An empty executive dashboard explains itself: the action's
        help names the credits and earnings that feed it."""
        _menus, actions = self._executive_menus()
        help_text = ' '.join(a.help or '' for a in actions).lower()
        self.assertIn('credit', help_text)
        self.assertIn('earning', help_text)

"""Buckets of the incentive analysis (EMPTY-13).

Requirements: FR-SAP3-0001, BR-SAP3-0002
"""
import itertools
from datetime import date
from unittest import SkipTest

from odoo import Command
from odoo.tests import tagged

from .common import AnalyticsCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
BUCKETS = (
    'amount_estimated', 'amount_pending', 'amount_earned', 'amount_held',
    'amount_approved', 'amount_exported', 'amount_reconciled',
)
_KEY = itertools.count(1)


class AnalysisFixture(AnalyticsCase):
    """Main-app ledger records of two companies, rebuilt for every test.

    The main app builds its ledger models in its own tasks; until it has, a test that creates
    them is skipped with that reason.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        both = cls.company_eu | cls.company_us
        cls.downtown = env['pos.config'].create({'name': 'Downtown', 'company_id': env.company.id})
        cls.uptown = env['pos.config'].create({'name': 'Uptown', 'company_id': env.company.id})
        cls.anna = env['hr.employee'].create({'name': 'Anna', 'company_id': cls.company_eu.id})
        cls.bob = env['hr.employee'].create({'name': 'Bob', 'company_id': cls.company_eu.id})
        cls.carl = env['hr.employee'].create({'name': 'Carl', 'company_id': cls.company_us.id})
        cls.adm = cls._incentive_user('an13_adm', 'admin', both)
        cls.fin_eu = cls._incentive_user('an13_fin', 'reviewer', cls.company_eu)

    @classmethod
    def _incentive_user(cls, login, group, companies, employee=None, stores=None):
        user = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'company_id': companies[0].id, 'company_ids': [Command.set(companies.ids)],
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id, cls.env.ref('%s.group_incentive_%s' % (MAIN, group)).id])],
        })
        if employee:
            user.incentive_employee_id = employee
        if stores:
            user.incentive_pos_config_ids = stores
        return user

    def setUp(self):
        super().setUp()
        self.graph = {}

    def _new(self, model, company, **vals):
        if model not in self.env:
            raise SkipTest('the main app has not built %s yet' % model)
        # sudo: test fixture, the main app's records are written by the setup, not by the user under test
        return self.env[model].with_company(company).sudo().create(dict(vals, company_id=company.id))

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
                'currency_id': currency.id, 'date': date(2026, 12, 2),
            }
        return dict(self.graph[key])

    def _earning(self, employee, amount, state, currency=None, store=None, **vals):
        company = employee.company_id
        base = self._graph(company, currency or company.currency_id)
        base.update(vals, employee_id=employee.id, amount=amount, state=state, earning_key='e%d' % next(_KEY))
        if store:
            base['pos_config_id'] = store.id
        return self._new('incentive.earning', company, **base)

    def _adjustment(self, earning, amount, state, reason='manual_recognition'):
        base = self._graph(earning.company_id, earning.currency_id)
        base.update(
            earning_id=earning.id, original_earning_id=earning.id, employee_id=earning.employee_id.id,
            amount=amount, state=state, reason_code_id=self.env.ref('%s.reason_%s' % (MAIN, reason)).id)
        for name in ('rule_id', 'plan_id', 'version_id'):
            base.pop(name)
        return self._new('incentive.earning.adjustment', earning.company_id, **base)

    def _estimate(self, employee, amount):
        base = self._graph(employee.company_id, employee.company_id.currency_id)
        base.update(employee_id=employee.id, amount=amount)
        base.pop('period_id')
        return self._new('incentive.estimate', employee.company_id, **base)

    def _credit(self, employee, net, store=None):
        base = self._graph(employee.company_id, employee.company_id.currency_id)
        base.update(employee_id=employee.id, net_amount=net, credit_key='c%d' % next(_KEY))
        base.pop('rule_id')
        if store:
            base['pos_config_id'] = store.id
        return self._new('incentive.credit', employee.company_id, **base)

    def _read(self, user, domain=()):
        return self.env['incentive.analysis'].with_user(user).search(list(domain))

    def _sums(self, user, domain, names=BUCKETS):
        rows = self.env['incentive.analysis'].with_user(user).read_group(domain, [], ['%s:sum' % n for n in names])
        return {name: (value or 0.0) for name, value in zip(names, rows[0] if rows else ())}


@tagged('post_install', '-at_install')
class TestBuckets(AnalysisFixture):

    def test_amounts_by_bucket(self):
        """Requirements: FR-SAP3-0001. Earned 100.00, approved 50.00, exported 30.00, an estimate of
        20.00 and a 40.00 earning reversed by -40.00 show 20.00 / 100.00 / 50.00 / 30.00 and nothing
        for the reversed earning."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.anna, 50.0, 'approved')
        self._earning(self.anna, 30.0, 'exported')
        self._estimate(self.anna, 20.0)
        reversed_earning = self._earning(self.anna, 40.0, 'reversed')
        self._adjustment(reversed_earning, -40.0, 'approved', reason='return_reversal')
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertEqual(
            (sums['amount_estimated'], sums['amount_earned'], sums['amount_approved'], sums['amount_exported']),
            (20.0, 100.0, 50.0, 30.0))
        self.assertEqual(sum(sums.values()), 200.0)

    def test_adjustments_count_by_state(self):
        """Requirements: FR-SAP3-0001. A refused, cancelled, submitted or draft adjustment is in no
        bucket; an approved one is approved."""
        earning = self._earning(self.anna, 100.0, 'earned')
        for state in ('refused', 'cancelled', 'submitted', 'draft'):
            self._adjustment(earning, 25.0, state)
        self._adjustment(earning, 7.0, 'approved')
        sums = self._sums(self.adm, [('employee_id', '=', self.anna.id)])
        self.assertEqual((sums['amount_earned'], sums['amount_approved']), (100.0, 7.0))
        self.assertEqual(sum(sums.values()), 107.0)

    def test_each_amount_in_one_bucket(self):
        """Requirements: BR-SAP3-0002. A row carries its amount in exactly one bucket column, and the
        cost and liability columns follow the buckets."""
        self._earning(self.anna, 100.0, 'earned')
        self._earning(self.anna, 50.0, 'held')
        self._earning(self.anna, 30.0, 'exported')
        rows = self._read(self.adm, [('employee_id', '=', self.anna.id)])
        for row in rows:
            self.assertEqual(sum(1 for name in BUCKETS if row[name]), 1)
        self.assertEqual(sum(rows.mapped('amount_cost')), 180.0)
        self.assertEqual(sum(rows.mapped('amount_liability')), 150.0)

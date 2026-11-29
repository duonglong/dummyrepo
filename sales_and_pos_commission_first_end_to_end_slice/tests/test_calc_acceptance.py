"""Acceptance tests of EMPTY-25 (pure calculation core).

Requirements: BR-SAP-0005, NFR-SAP-0004, NFR-SAP-0008, FR-SAP-0016 (SC-SAP-0016-1, matching part)

Field names of the published dataclasses are not fixed by the design; this file
decides them (recorded in the module note):
  LineCtx(channel, category, net_sales, cost, quantity)       strings / Decimal
  RuleTerms(rule_type, rate_percent, fixed_amount, milestone_percent,
            margin_floor_percent, tiers)                       tiers = ((from, to|None, rate), ...)
  CondNode(node_type 'group'|'leaf', logic 'all'|'any', children, dimension,
           operator 'in'|'eq', values, negate)
  Share(employee_id, role, percent)
  prorate period/effective = (date_from, date_to) inclusive tuples
Tree depth counts every node on the path (group > group > leaf = 3); the node-count
boundary of 30 is not tested exactly because FR (conditions) and design (nodes)
differ on whether groups count.
"""
import importlib
import os
import re
from datetime import date
from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

M = 'sales_and_pos_commission_first_end_to_end_slice'


def calc(name):
    return importlib.import_module('odoo.addons.%s.services.calc.%s' % (M, name))


def leaf(dimension, *values, operator='in', negate=False):
    return calc('types').CondNode(node_type='leaf', dimension=dimension,
                                  operator=operator, values=tuple(values), negate=negate)


def group(logic, *children):
    return calc('types').CondNode(node_type='group', logic=logic, children=tuple(children))


@tagged('post_install', '-at_install')
class TestMoneyAcceptance(TransactionCase):
    """Requirements: BR-SAP-0005, NFR-SAP-0004."""

    def test_round_half_up(self):
        money = calc('money')
        self.assertEqual(money.round_half_up(D('0.125'), D('0.01')), D('0.13'))
        self.assertEqual(money.round_half_up(D('0.135'), D('0.01')), D('0.14'))
        self.assertEqual(money.round_half_up(D('0.124'), D('0.01')), D('0.12'))
        self.assertEqual(money.round_half_up(D('24.6912'), D('0.01')), D('24.69'))
        self.assertIsInstance(money.round_half_up(D('0.125'), D('0.01')), D)

    def test_percent_of_base_rounds_to_cent(self):
        money = calc('money')
        raw = D('1234.56') * D('0.02')
        self.assertEqual(money.round_half_up(raw, D('0.01')), D('24.69'))

    def test_convert_multiplies_by_rate_as_odoo_returns_it(self):
        money = calc('money')
        self.assertEqual(money.convert(D('1000.00'), D('0.92')), D('920.00'))
        self.assertEqual(money.convert(D('100'), D('1.0870')), D('108.70'))
        self.assertIsInstance(money.convert(D('100'), D('1.0870')), D)

    def test_deterministic(self):
        money = calc('money')
        self.assertEqual(money.convert(D('33.33'), D('1.1')), money.convert(D('33.33'), D('1.1')))


@tagged('post_install', '-at_install')
class TestAmountsAcceptance(TransactionCase):
    """Requirements: FR-SAP-0012, FR-SAP-0013, FR-SAP-0014, FR-SAP-0015, NFR-SAP-0008."""

    def _ctx(self, **kw):
        vals = dict(channel='pos', category='Phones', net_sales=D('1000.00'),
                    cost=D('0'), quantity=D('1'))
        vals.update(kw)
        return calc('types').LineCtx(**vals)

    def _rule(self, **kw):
        return calc('types').RuleTerms(**kw)

    def _cent(self, value):
        return calc('money').round_half_up(value, D('0.01'))

    def test_flat_rate(self):
        result = calc('amounts').rule_amount(
            self._rule(rule_type='flat', rate_percent=D('2')),
            self._ctx(net_sales=D('1234.56')), D('0'))
        self.assertEqual(result.base, D('1234.56'))
        self.assertEqual(result.rate, D('2'))
        self.assertEqual(self._cent(result.amount), D('24.69'))
        self.assertIsInstance(result.amount, D)

    def test_tiered_rate_by_attainment_band(self):
        tiers = ((D('0'), D('80'), D('1')), (D('80'), None, D('2')))
        rule = self._rule(rule_type='tiered', tiers=tiers)
        high = calc('amounts').rule_amount(rule, self._ctx(), D('85'))
        self.assertEqual(high.rate, D('2'))
        self.assertEqual(self._cent(high.amount), D('20.00'))
        low = calc('amounts').rule_amount(rule, self._ctx(), D('50'))
        self.assertEqual(low.rate, D('1'))
        self.assertEqual(self._cent(low.amount), D('10.00'))

    def test_margin_rule_pays_on_margin_above_floor(self):
        rule = self._rule(rule_type='margin', rate_percent=D('10'),
                          margin_floor_percent=D('20'))
        result = calc('amounts').rule_amount(
            rule, self._ctx(net_sales=D('1000.00'), cost=D('700.00')), D('0'))
        self.assertEqual(result.base, D('100.00'))
        self.assertEqual(self._cent(result.amount), D('10.00'))

    def test_fixed_bonus_pays_its_amount(self):
        rule = self._rule(rule_type='fixed_bonus', fixed_amount=D('500.00'))
        result = calc('amounts').rule_amount(rule, self._ctx(), D('100'))
        self.assertEqual(self._cent(result.amount), D('500.00'))

    def test_accelerator_pays_nothing_below_its_milestone(self):
        rule = self._rule(rule_type='accelerator', rate_percent=D('3'),
                          milestone_percent=D('100'))
        result = calc('amounts').rule_amount(rule, self._ctx(), D('90'))
        self.assertEqual(self._cent(result.amount), D('0.00'))

    def test_cap_limits_payable(self):
        payable, capped = calc('amounts').apply_caps(
            D('1250.00'), D('0'), D('1000.00'), None, None)
        self.assertEqual((payable, capped), (D('1000.00'), D('250.00')))

    def test_cap_counts_what_was_already_earned(self):
        payable, capped = calc('amounts').apply_caps(
            D('500.00'), D('800.00'), D('1000.00'), None, None)
        self.assertEqual((payable, capped), (D('200.00'), D('300.00')))

    def test_below_cap_pays_everything(self):
        payable, capped = calc('amounts').apply_caps(
            D('100.00'), D('0'), D('1000.00'), None, None)
        self.assertEqual((payable, capped), (D('100.00'), D('0.00')))

    def test_budget_and_individual_maximum_limit_too(self):
        amounts = calc('amounts')
        self.assertEqual(amounts.apply_caps(D('300.00'), D('0'), None, D('120.00'), None),
                         (D('120.00'), D('180.00')))
        self.assertEqual(amounts.apply_caps(D('300.00'), D('0'), None, None, D('50.00')),
                         (D('50.00'), D('250.00')))


@tagged('post_install', '-at_install')
class TestConditionsAcceptance(TransactionCase):
    """Requirements: FR-SAP-0016 (SC-SAP-0016-1 ALL group; depth limit 3), NFR-SAP-0008."""

    def _ctx(self, **kw):
        vals = dict(channel='pos', category='Phones', net_sales=D('100'),
                    cost=D('0'), quantity=D('1'))
        vals.update(kw)
        return calc('types').LineCtx(**vals)

    def test_all_group_matches_pos_phones_not_sales_phones(self):
        tree = group('all', leaf('category', 'Phones'), leaf('channel', 'pos'))
        ev = calc('conditions').evaluate
        self.assertTrue(ev(tree, self._ctx()).matched)
        sales = ev(tree, self._ctx(channel='sale'))
        self.assertFalse(sales.matched)
        self.assertIn('channel', sales.reason)

    def test_any_group_and_exclude(self):
        ev = calc('conditions').evaluate
        any_tree = group('any', leaf('category', 'Tablets'), leaf('channel', 'pos'))
        self.assertTrue(ev(any_tree, self._ctx()).matched)
        excl = group('all', leaf('category', 'Phones', negate=True))
        self.assertFalse(ev(excl, self._ctx()).matched)

    def test_skip_reason_names_actual_and_needed(self):
        res = calc('conditions').evaluate(leaf('category', 'Phones'), self._ctx(category='Tablets'))
        self.assertFalse(res.matched)
        self.assertIn('Tablets', res.reason)
        self.assertIn('Phones', res.reason)

    def test_depth_three_accepted_depth_four_refused(self):
        ev = calc('conditions').evaluate
        ok = group('all', group('any', leaf('channel', 'pos')))
        self.assertTrue(ev(ok, self._ctx()).matched)
        too_deep = group('all', group('all', group('all', leaf('channel', 'pos'))))
        exceptions = importlib.import_module('odoo.addons.%s.services.base.exceptions' % M)
        with self.assertRaises(exceptions.CalcError):
            ev(too_deep, self._ctx())

    def test_too_many_conditions_refused(self):
        ev = calc('conditions').evaluate
        exceptions = importlib.import_module('odoo.addons.%s.services.base.exceptions' % M)
        few = group('all', *[leaf('channel', 'pos') for _ in range(29)])
        self.assertTrue(ev(few, self._ctx()).matched)
        many = group('all', *[leaf('channel', 'pos') for _ in range(31)])
        with self.assertRaises(exceptions.CalcError):
            ev(many, self._ctx())


@tagged('post_install', '-at_install')
class TestSplitDistributeProrateAcceptance(TransactionCase):
    """Requirements: FR-SAP-0021 (cap), NFR-SAP-0004, BR-SAP-0005."""

    def _share(self, employee_id, role, percent):
        return calc('types').Share(employee_id=employee_id, role=role, percent=D(percent))

    def test_split_over_cap_refused_naming_excess(self):
        exceptions = importlib.import_module('odoo.addons.%s.services.base.exceptions' % M)
        with self.assertRaises(exceptions.SplitError) as cm:
            calc('split').allocate(
                [self._share(1, 'deal_owner', '70'), self._share(2, 'assisted_by', '40')],
                D('100'), {'deal_owner', 'assisted_by'})
        self.assertIn('10%', str(cm.exception))

    def test_split_role_not_allowed_refused_naming_role(self):
        exceptions = importlib.import_module('odoo.addons.%s.services.base.exceptions' % M)
        with self.assertRaises(exceptions.SplitError) as cm:
            calc('split').allocate(
                [self._share(1, 'deal_owner', '60'), self._share(2, 'closer', '40')],
                D('100'), {'deal_owner'})
        self.assertIn('closer', str(cm.exception))

    def test_split_within_cap_returns_shares(self):
        shares = calc('split').allocate(
            [self._share(1, 'deal_owner', '70'), self._share(2, 'assisted_by', '30')],
            D('100'), {'deal_owner', 'assisted_by'})
        self.assertEqual([s.percent for s in shares], [D('70'), D('30')])

    def test_distribute_difference_on_largest(self):
        dist = calc('distribute').distribute
        self.assertEqual(dist(D('100.00'), [D(1), D(1), D(1)], D('0.01')),
                         [D('33.34'), D('33.33'), D('33.33')])
        self.assertEqual(dist(D('100.00'), [D(3), D(1)], D('0.01')), [D('75.00'), D('25.00')])

    def test_distribute_always_sums_to_total(self):
        dist = calc('distribute').distribute
        for total, weights in ((D('100.00'), [D(1), D(1), D(1)]),
                               (D('0.10'), [D(1), D(1), D(1)]),
                               (D('1000.01'), [D(7), D(2), D(1)]),
                               (D('5.00'), [D(1)] * 7)):
            parts = dist(total, weights, D('0.01'))
            self.assertEqual(sum(parts), total, (total, weights))
            self.assertEqual(len(parts), len(weights))
            self.assertTrue(all(isinstance(p, D) for p in parts))

    def test_prorate_by_calendar_days(self):
        pr = calc('prorate').prorate
        period = (date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(pr(D('3100.00'), period, (date(2026, 12, 17), date(2026, 12, 31))),
                         D('1500.00'))
        self.assertEqual(pr(D('3100.00'), period, period), D('3100.00'))
        self.assertEqual(pr(D('3100.00'), period, (date(2026, 12, 31), date(2026, 12, 31))),
                         D('100.00'))


@tagged('post_install', '-at_install')
class TestCalcIsPureAcceptance(TransactionCase):
    """Requirements: NFR-SAP-0008 (no env, models or ORM imports in services/calc)."""

    def test_calc_modules_import_no_odoo_orm(self):
        pkg = importlib.import_module('odoo.addons.%s.services.calc' % M)
        folder = os.path.dirname(pkg.__file__)
        files = [f for f in os.listdir(folder) if f.endswith('.py')]
        for name in ('types', 'money', 'amounts', 'conditions', 'split', 'distribute', 'prorate'):
            self.assertIn(name + '.py', files)
        pattern = re.compile(r'^\s*(from|import)\s+odoo\b', re.M)
        for fname in files:
            with open(os.path.join(folder, fname)) as handle:
                for line in handle.read().splitlines():
                    if pattern.match(line):
                        self.assertIn('exceptions', line, '%s imports %s' % (fname, line))

    def test_dataclasses_are_frozen_and_replaceable(self):
        import dataclasses
        types = calc('types')
        rule = types.RuleTerms(rule_type='flat', rate_percent=D('2'))
        proposed = dataclasses.replace(rule, rate_percent=D('3'))
        self.assertEqual(rule.rate_percent, D('2'))
        self.assertEqual(proposed.rate_percent, D('3'))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            rule.rate_percent = D('9')

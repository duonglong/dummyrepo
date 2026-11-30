from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from ...services.base.exceptions import CalcError
from ...services.calc import amounts
from ...services.calc.types import LineCtx, RuleTerms


@tagged('post_install', '-at_install')
class TestAmounts(BaseCase):
    """Requirements: FR-SAP-0012, FR-SAP-0013, FR-SAP-0014, FR-SAP-0015"""

    def test_accelerator_pays_rate_on_base_after_milestone(self):
        rule = RuleTerms(rule_type='accelerator', rate_percent=D('3'), milestone_percent=D('100'))
        result = amounts.rule_amount(rule, LineCtx(net_sales=D('1000')), D('125'))
        self.assertEqual(result.amount, D('6'))

    def test_spiff_pays_per_unit(self):
        rule = RuleTerms(rule_type='spiff', fixed_amount=D('2.50'))
        result = amounts.rule_amount(rule, LineCtx(quantity=D('4')), D('0'))
        self.assertEqual(result.amount, D('10.00'))

    def test_tier_report_and_unknown_type(self):
        band = (D('0'), None, D('1'))
        rule = RuleTerms(rule_type='tiered', tiers=(band,))
        self.assertEqual(amounts.rule_amount(rule, LineCtx(net_sales=D('100')), D('5')).tier, band)
        with self.assertRaises(CalcError):
            amounts.rule_amount(RuleTerms(rule_type='nope'), LineCtx(), D('0'))

    def test_margin_below_floor_pays_nothing(self):
        rule = RuleTerms(rule_type='margin', rate_percent=D('10'), margin_floor_percent=D('20'))
        ctx = LineCtx(net_sales=D('1000'), cost=D('900'))
        self.assertEqual(amounts.rule_amount(rule, ctx, D('0')).amount, D('0'))

    def test_caps_apply_the_tightest_limit_and_never_go_negative(self):
        self.assertEqual(amounts.apply_caps(D('100'), D('0'), D('1000'), D('30'), D('60')),
                         (D('30'), D('70')))
        self.assertEqual(amounts.apply_caps(D('100'), D('1200'), D('1000'), None, None),
                         (D('0'), D('100')))

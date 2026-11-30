from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from ...services.base.exceptions import CalcError
from ...services.calc import conditions
from ...services.calc.types import CondNode, LineCtx


@tagged('post_install', '-at_install')
class TestConditions(BaseCase):
    """Requirements: FR-SAP-0016"""

    def test_reason_text_and_negation(self):
        ctx = LineCtx(category='Tablets', channel='pos', net_sales=D('1'))
        node = CondNode(node_type='leaf', dimension='category', values=('Phones',))
        self.assertEqual(conditions.evaluate(node, ctx).reason, 'category is Tablets, needs Phones')
        excluded = CondNode(node_type='leaf', dimension='category', values=('Tablets',), negate=True)
        self.assertEqual(conditions.evaluate(excluded, ctx).reason,
                         'category is Tablets, must not be Tablets')

    def test_any_group_gives_every_reason_when_nothing_matches(self):
        ctx = LineCtx(category='Tablets', channel='sale')
        node = CondNode(node_type='group', logic='any', children=(
            CondNode(dimension='category', values=('Phones',)),
            CondNode(dimension='channel', values=('pos',))))
        result = conditions.evaluate(node, ctx)
        self.assertFalse(result.matched)
        self.assertIn('category', result.reason)
        self.assertIn('channel', result.reason)

    def test_numeric_operators_and_not_in(self):
        ctx = LineCtx(category='Phones', net_sales=D('1000'))
        self.assertTrue(conditions.evaluate(
            CondNode(dimension='net_sales', operator='gte', values=(500,)), ctx).matched)
        self.assertTrue(conditions.evaluate(
            CondNode(dimension='net_sales', operator='lte', values=(1000,)), ctx).matched)
        low = conditions.evaluate(
            CondNode(dimension='net_sales', operator='gte', values=(2000,)), ctx)
        self.assertFalse(low.matched)
        self.assertEqual(low.reason, 'net_sales is 1000, needs at least 2000')
        self.assertFalse(conditions.evaluate(
            CondNode(dimension='category', operator='not_in', values=('Phones',)), ctx).matched)
        self.assertTrue(conditions.evaluate(
            CondNode(dimension='category', operator='not_in', values=('Tablets',)), ctx).matched)

    def test_unknown_operator_node_type_logic_dimension_refused(self):
        ctx = LineCtx()
        for node in (
            CondNode(dimension='category', operator='like', values=('a',)),
            CondNode(node_type='branch'),
            CondNode(node_type='group', logic='xor', children=(CondNode(dimension='category'),)),
            CondNode(dimension='colour', values=('red',)),
            CondNode(dimension='net_sales', operator='gte', values=(1, 2)),
        ):
            with self.assertRaises(CalcError):
                conditions.evaluate(node, ctx)

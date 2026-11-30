from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import BaseCase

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

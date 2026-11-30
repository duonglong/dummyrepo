from datetime import date
from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from ...services.base.exceptions import CalcError, SplitError
from ...services.calc import distribute, prorate, split
from ...services.calc.types import Share


@tagged('post_install', '-at_install')
class TestSplitDistributeProrate(BaseCase):
    """Requirements: FR-SAP-0021, FR-SAP-0006, NFR-SAP-0004"""

    def test_split_at_cap_is_allowed_and_over_cap_names_excess(self):
        shares = [Share(1, 'a', D('60')), Share(2, 'b', D('40'))]
        self.assertEqual(split.allocate(shares, D('100'), {'a', 'b'}), shares)
        with self.assertRaisesRegex(SplitError, 'over the cap by 0.5%'):
            split.allocate(shares + [Share(3, 'a', D('0.5'))], D('100'), {'a', 'b'})

    def test_distribute_negative_difference_and_bad_weights(self):
        parts = distribute.distribute(D('1.00'), [D(1), D(1), D(1), D(1), D(1), D(1)], D('0.01'))
        self.assertEqual(sum(parts), D('1.00'))
        with self.assertRaises(CalcError):
            distribute.distribute(D('1.00'), [D(0)], D('0.01'))

    def test_prorate_clamps_to_the_period_and_gives_zero_outside(self):
        period = (date(2026, 12, 1), date(2026, 12, 31))
        wide = (date(2026, 11, 1), date(2027, 1, 31))
        self.assertEqual(prorate.prorate(D('3100'), period, wide), D('3100'))
        outside = (date(2027, 1, 1), date(2027, 1, 5))
        self.assertEqual(prorate.prorate(D('3100'), period, outside), D('0'))

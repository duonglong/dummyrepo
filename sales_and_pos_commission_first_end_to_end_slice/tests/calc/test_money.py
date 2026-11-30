from decimal import Decimal as D

from odoo.tests import tagged
from odoo.tests.common import BaseCase

from ...services.calc import money


@tagged('post_install', '-at_install')
class TestMoney(BaseCase):
    """Requirements: BR-SAP-0005, NFR-SAP-0004"""

    def test_half_up_and_non_cent_rounding(self):
        self.assertEqual(money.round_half_up(D('2.5'), D('1')), D('3'))
        self.assertEqual(money.round_half_up(D('0.125'), D('0.01')), D('0.13'))
        self.assertEqual(money.round_half_up(D('1.12'), D('0.05')), D('1.10'))

    def test_to_decimal_uses_string_of_float(self):
        self.assertEqual(money.to_decimal(0.1), D('0.1'))
        self.assertEqual(money.to_decimal(D('2')), D('2'))

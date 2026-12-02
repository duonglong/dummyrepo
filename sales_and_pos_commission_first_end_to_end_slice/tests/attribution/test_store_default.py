"""Store default employee: screen and create-path checks.

Requirements: FR-SAP-071, FR-SAP-072
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .test_store_default_acceptance import TestStoreDefaultAcceptance as _Base


@tagged('post_install', '-at_install')
class TestStoreDefaultScreen(_Base):
    """Requirements: FR-SAP-071. Screen check UX-SAP-009 (the form is read through its arch)."""

    def test_the_form_has_its_own_labelled_page_with_an_editable_and_a_read_only_field(self):
        arch = self.env['pos.config'].with_user(self.ida).get_view(
            self.env.ref('point_of_sale.pos_config_view_form').id)['arch']
        self.assertIn('name="incentives"', arch)
        self.assertEqual(arch.count('name="incentive_default_employee_id"'), 1)
        self.assertNotIn('readonly="1"', arch.split('name="incentive_default_employee_id"')[1].split('/>')[0])

    def test_a_non_administrator_sees_the_field_read_only(self):
        arch = self.env['pos.config'].with_user(self.ben_user).get_view(
            self.env.ref('point_of_sale.pos_config_view_form').id)['arch']
        self.assertIn('readonly="1"', arch.split('name="incentive_default_employee_id"')[1].split('/>')[0])

    def test_creating_a_store_with_a_default_needs_the_administrator_right(self):
        with self.assertRaises(AccessError):
            self.env['pos.config'].with_user(self.ben_user).create(
                {'name': 'New store', 'incentive_default_employee_id': self.paul.id})

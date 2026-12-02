"""Screen and form checks of the participants on each sales order line.

Requirements: FR-SAP-0022, FR-SAP-073
"""
from odoo import Command
from odoo.tests import tagged

from ..common_m2 import service
from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestLineParticipantsView(AttributionCommon):
    """Requirements: FR-SAP-073. The button of the dialog is left to the screen review: this opens no dialog."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rep_user.write({'group_ids': [Command.link(cls.env.ref('sales_team.group_sale_salesman_all_leads').id)]})

    def test_line_form_carries_participants_and_the_list_a_summary(self):
        arch = self.env['sale.order'].with_user(self.rep_user).get_view(
            self.env.ref('sale.view_order_form').id)['arch']
        self.assertIn('incentive_participants_summary', arch)
        self.assertIn('incentive_participants_editable', arch)

    def test_empty_line_says_the_order_participants_apply(self):
        order = self._order(self.rep_user)
        summary = order.with_user(self.rep_user).order_line.incentive_participants_summary
        self.assertEqual(summary, "Order's participants")

    def test_line_summary_names_the_participants(self):
        dana = self._employee('Dana Summary')
        order = self._order(self.rep_user)
        order.order_line.with_user(self.rep_user).write({
            'incentive_participant_ids': [self._participant(dana, 'assisted_by', 100.0)]})
        self.assertEqual(order.with_user(self.rep_user).order_line.incentive_participants_summary, 'Dana Summary 100%')

    def test_limits_without_version(self):
        order = self._order(self.rep_user)
        self.assertIsNone(service('attribution.participants').check_participants(order))

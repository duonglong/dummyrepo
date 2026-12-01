"""Split rules entered on the sales order tab and checked at capture.

Requirements: FR-SAP-0021, FR-SAP-0022, BR-SAP-0003
"""
from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestSplitRules(AttributionCommon):
    """Requirements: FR-SAP-0021, BR-SAP-0003."""

    def test_the_sum_of_captured_shares_never_passes_the_cap(self):
        version = self._sales_version(split_cap_percent=90.0)
        order = self._order()
        order.incentive_participant_ids = [
            self._participant(self.ben, 'deal_owner', 50.0), self._participant(self.rep2_emp, 'closer', 40.0)]
        self.assertEqual(sum(a.share_percent for a in self._capture(order, version)), 90.0)

    def test_participants_over_100_percent_are_refused_when_entered(self):
        order = self._order()
        with self.assertRaises(ValidationError) as caught:
            order.incentive_participant_ids = [
                self._participant(self.ben, 'deal_owner', 70.0), self._participant(self.rep2_emp, 'closer', 40.0)]
        self.assertIn('10%', str(caught.exception))

    def test_participants_are_entered_on_the_order_form_tab(self):
        """Requirements: FR-SAP-0021. Form sets the tab lines and saves; the tab has no button to press."""
        self.rep_user.group_ids = [Command.link(self.env.ref('sales_team.group_sale_salesman').id)]
        order = self._order(self.rep_user)
        with Form(order.with_user(self.rep_user)) as form:
            with form.incentive_participant_ids.new() as line:
                line.employee_id = self.rep2_emp
                line.role_id = self._role('assisted_by')
                line.share_percent = 30.0
        self.assertEqual(order.incentive_participant_ids.share_percent, 30.0)
        self.assertEqual(order.incentive_participant_ids.company_id, order.company_id)

    def test_a_line_of_one_order_is_split_apart_from_other_orders(self):
        version = self._sales_version(line_level_split=True)
        order = self._order(lines=2)
        first, second = order.order_line.sorted('id')
        first.incentive_participant_ids = [self._participant(self.rep2_emp, 'deal_owner', 100.0)]
        other = self._order()
        other.order_line.incentive_participant_ids = [self._participant(self.anna, 'deal_owner', 100.0)]
        credited = self._capture(order, version)
        self.assertEqual({a.employee_id for a in credited}, {self.rep2_emp})
        self.assertEqual({a.line_id for a in credited}, {first.id})

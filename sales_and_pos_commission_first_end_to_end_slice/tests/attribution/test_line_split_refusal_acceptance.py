"""Acceptance tests of EMPTY-56: line participants are refused when no plan in force splits credit by line.

Requirements: FR-SAP-0022
Scenarios: SC-SAP-0022-1 (the scenarios "Plan does not split credit by line", "No plan in force for the order",
"Order participants still accepted"; "Service line to another employee" is locked in test_attribution_acceptance).

Names decided here: the participants are set with ``write`` on the order line as the salesperson (the sales order
screen and its dialog are left to the build); the refusal is a ValidationError whose message says the plan does not
split credit by line (key phrase: "split credit by line"); a plan is in force for the order when an active version
of the order's company covers the order date; ``line_level_split`` is the version term of the design.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..test_attribution_acceptance import AttributionCommon

PHRASE = 'split credit by line'


@tagged('post_install', '-at_install')
class TestLineSplitRefusalAcceptance(AttributionCommon):
    """Requirements: FR-SAP-0022. Scenario: SC-SAP-0022-1."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rep_user.write({'group_ids': [Command.link(cls.env.ref('sales_team.group_sale_salesman_all_leads').id)]})
        cls.dana = cls._employee('Dana Technician 56')

    def _version(self, line_level_split, **terms):
        roles = self._role('deal_owner') | self._role('assisted_by')
        return self._sales_version(
            allowed_role_ids=[Command.set(roles.ids)], line_level_split=line_level_split, **terms)

    def _quotation(self, day='2026-03-10'):
        phone, install = self._product('Phone 56', 800.0), self._product('Installation 56', 200.0)
        order = self._sale_order(self.rep_user, [(phone, 1, 800.0, 0.0, 0.0), (install, 1, 200.0, 0.0, 0.0)], day=day)
        _phone_line, install_line = order.order_line.sorted('id')
        return order, install_line

    def _set_line(self, line, employee, code='assisted_by', share=100.0):
        line.with_user(self.rep_user).write({
            'incentive_participant_ids': [self._participant(employee, code, share)]})

    def test_line_participants_refused_when_the_only_plan_has_line_split_off(self):
        self._version(False)
        _order, install = self._quotation()
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.dana)
        self.assertIn(PHRASE, str(caught.exception).lower())
        self.env.flush_all()
        self.assertFalse(install.incentive_participant_ids)

    def test_line_participants_refused_when_no_plan_is_in_force(self):
        self.assertFalse(self.env['incentive.plan.version'].search([('state', '=', 'active')]))
        _order, install = self._quotation()
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.dana, 'deal_owner')
        self.assertIn(PHRASE, str(caught.exception).lower())
        self.assertFalse(install.incentive_participant_ids)

    def test_line_participants_refused_when_the_plan_starts_after_the_order_date(self):
        """Boundary: the plan's dates must cover the order date; one day before the start is not covered."""
        self._version(True, date_start=date(2026, 3, 11), activate_on='2026-03-11')
        _order, install = self._quotation(day='2026-03-10')
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.dana)
        self.assertIn(PHRASE, str(caught.exception).lower())
        self.assertFalse(install.incentive_participant_ids)

    def test_line_participants_accepted_when_the_plan_starts_on_the_order_date(self):
        """Boundary: the start date itself is covered."""
        self._version(True, date_start=date(2026, 3, 10), activate_on='2026-03-10')
        _order, install = self._quotation(day='2026-03-10')
        self._set_line(install, self.dana)
        self.assertEqual(install.incentive_participant_ids.employee_id, self.dana)

    def test_one_plan_allowing_line_split_is_enough(self):
        self._version(False)
        self._version(True)
        _order, install = self._quotation()
        self._set_line(install, self.dana)
        self.assertEqual(install.incentive_participant_ids.employee_id, self.dana)

    def test_order_participants_are_still_accepted_when_the_plan_has_line_split_off(self):
        self._version(False)
        order, install = self._quotation()
        order.with_user(self.rep_user).write({
            'incentive_participant_ids': [self._participant(self.ben, 'deal_owner', 100.0)]})
        self.assertEqual(order.incentive_participant_ids.employee_id, self.ben)
        self.assertEqual(order.incentive_participant_ids.share_percent, 100.0)
        self.assertFalse(install.incentive_participant_ids)

    def test_order_participants_are_still_accepted_when_no_plan_is_in_force(self):
        order, _install = self._quotation()
        order.with_user(self.rep_user).write({
            'incentive_participant_ids': [self._participant(self.ben, 'deal_owner', 100.0)]})
        self.assertEqual(order.incentive_participant_ids.employee_id, self.ben)

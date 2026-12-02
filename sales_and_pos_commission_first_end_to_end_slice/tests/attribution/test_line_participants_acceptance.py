"""Acceptance tests of EMPTY-54: participants on each sales order line, checked when saved.

Requirements: FR-SAP-0022, FR-SAP-073
Scenarios: SC-SAP-073-01

Names decided here: ``services.attribution.participants.check_participants(order, line=None)`` returns None or
raises ValidationError (its message names the excess as ``10%`` or the role); ``sale.order.incentive_participants_editable``
(design) is read as the user it is asked for; the plan versions "in scope" of an order are the active versions of
the order's company; a refusal of a split names the role (any case) or the excess percent.
The Participants button and dialog of the order line (UX-SAP-010) are not in the design with field names, so the
tests set the participants with ``write`` on the line as the salesperson; the dialog and the hint of an empty
line are left to the build. A change after capture is accepted either as a refusal or as a change request: the
test only requires that the participants of the line are not written directly.
"""
from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from ..common_m2 import service
from ..test_attribution_acceptance import AttributionCommon


@tagged('post_install', '-at_install')
class TestLineParticipantsAcceptance(AttributionCommon):
    """Requirements: FR-SAP-0022, FR-SAP-073. Scenario: SC-SAP-073-01."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        sales = cls.env.ref('sales_team.group_sale_salesman_all_leads')
        for user in (cls.rep_user, cls.rep2_user, cls.mgr):
            user.write({'group_ids': [Command.link(sales.id)]})
        cls.dana = cls._employee('Dana Technician')
        cls.tom_user = cls.rep2_user

    def _roles(self, *codes):
        return [Command.set(sum((self._role(code) for code in codes), self.env['incentive.attribution.role']).ids)]

    def _split_version(self, codes=('deal_owner', 'assisted_by'), **terms):
        return self._sales_version(
            allowed_role_ids=self._roles(*codes), line_level_split=True, **terms)

    def _two_line_order(self):
        phone, install = self._product('Phone 73', 800.0), self._product('Installation 73', 200.0)
        order = self._sale_order(self.rep_user, [(phone, 1, 800.0, 0.0, 0.0), (install, 1, 200.0, 0.0, 0.0)])
        phone_line, install_line = order.order_line.sorted('id')
        return order, phone_line, install_line

    def _set_line(self, line, user, parts):
        line.with_user(user).write({'incentive_participant_ids': [self._participant(*part) for part in parts]})

    # ---- the flag ---------------------------------------------------------------------------
    def test_the_flag_is_true_for_the_salesperson_a_manager_and_an_administrator(self):
        order, _phone, _install = self._two_line_order()
        for user in (self.rep_user, self.mgr, self.adm):
            self.assertIs(order.with_user(user).incentive_participants_editable, True, user.login)

    def test_the_flag_is_false_for_another_representative(self):
        order, _phone, _install = self._two_line_order()
        self.assertIs(order.with_user(self.tom_user).incentive_participants_editable, False)

    def test_another_representative_cannot_write_line_participants(self):
        """Tom opens Ben's order: the line participants are read-only for him."""
        self._split_version()
        order, _phone, install = self._two_line_order()
        self.assertIs(order.with_user(self.tom_user).incentive_participants_editable, False)
        with self.assertRaises(AccessError):
            self._set_line(install, self.tom_user, [(self.dana, 'assisted_by', 100.0)])
        self.assertFalse(install.incentive_participant_ids)

    # ---- saving and refusing -------------------------------------------------------------------
    def test_rep_sets_line_participants_and_the_other_line_keeps_the_order_split(self):
        version = self._split_version()
        order, phone, install = self._two_line_order()
        self.assertIs(order.with_user(self.rep_user).incentive_participants_editable, True)
        order.with_user(self.rep_user).write({'incentive_participant_ids': [self._participant(self.ben, 'deal_owner', 100.0)]})
        self._set_line(install, self.rep_user, [(self.dana, 'assisted_by', 100.0)])
        self.assertEqual(install.incentive_participant_ids.employee_id, self.dana)
        self.assertEqual(install.incentive_participant_ids.share_percent, 100.0)
        self.assertFalse(phone.incentive_participant_ids)
        credited = self._capture(order, version)
        employees_on_phone = {a.employee_id for a in credited if a.line_id in (phone.id, 0)}
        self.assertIn(self.ben, employees_on_phone)
        self.assertNotIn(self.dana, employees_on_phone)
        self.assertEqual({a.employee_id for a in credited if a.line_id == install.id}, {self.dana})

    def test_shares_over_the_cap_on_a_line_are_refused_when_saved(self):
        self._split_version()
        order, _phone, install = self._two_line_order()
        self.assertIs(order.with_user(self.rep_user).incentive_participants_editable, True)
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.rep_user, [(self.ben, 'deal_owner', 70.0), (self.dana, 'assisted_by', 40.0)])
        self.assertIn('10%', str(caught.exception))

    def test_a_lower_cap_is_applied_to_a_line(self):
        self._split_version(split_cap_percent=80.0)
        _order, _phone, install = self._two_line_order()
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.rep_user, [(self.ben, 'deal_owner', 50.0), (self.dana, 'assisted_by', 40.0)])
        self.assertIn('10%', str(caught.exception))

    def test_a_role_the_plan_does_not_allow_on_a_line_is_refused_naming_the_role(self):
        self._split_version()
        _order, _phone, install = self._two_line_order()
        with self.assertRaises(ValidationError) as caught:
            self._set_line(install, self.rep_user, [(self.dana, 'closer', 100.0)])
        self.assertIn('closer', str(caught.exception).lower())
        self.assertFalse(install.incentive_participant_ids)

    def test_order_participants_are_refused_when_saved_by_the_same_rules(self):
        self._split_version()
        order, _phone, _install = self._two_line_order()
        with self.assertRaises(ValidationError) as caught:
            order.with_user(self.rep_user).write({'incentive_participant_ids': [
                self._participant(self.ben, 'deal_owner', 50.0), self._participant(self.dana, 'closer', 50.0)]})
        self.assertIn('closer', str(caught.exception).lower())

    def test_a_line_change_after_capture_is_not_written_directly(self):
        version = self._split_version()
        order, _phone, install = self._two_line_order()
        self._capture(order, version)
        try:
            with self.env.cr.savepoint():
                self._set_line(install, self.rep_user, [(self.dana, 'assisted_by', 100.0)])
        except UserError:
            pass   # a refusal that points to a change request is as good as a request created in its place
        self.assertNotIn(self.dana, install.incentive_participant_ids.employee_id)

    # ---- the service -------------------------------------------------------------------------------
    def test_check_participants_with_no_plan_version_accepts_any_role_at_100(self):
        order, _phone, install = self._two_line_order()
        self.assertFalse(self.env['incentive.plan.version'].search([('state', '=', 'active')]))
        self._set_line(install, self.rep_user, [(self.dana, 'closer', 100.0)])
        participants = service('attribution.participants')
        self.assertIsNone(participants.check_participants(order, install))
        self.assertIsNone(participants.check_participants(order))

    def test_check_participants_applies_the_strictest_cap_and_the_common_roles(self):
        self._split_version(codes=('deal_owner', 'assisted_by'))
        self._split_version(codes=('deal_owner', 'closer'), split_cap_percent=80.0)
        order, _phone, install = self._two_line_order()
        with self.assertRaises(ValidationError) as over:
            self._set_line(install, self.rep_user, [(self.ben, 'deal_owner', 90.0)])
        self.assertIn('10%', str(over.exception))
        with self.assertRaises(ValidationError) as only_first:
            self._set_line(install, self.rep_user, [(self.dana, 'assisted_by', 50.0)])
        self.assertIn('assisted', str(only_first.exception).lower())
        with self.assertRaises(ValidationError) as only_second:
            self._set_line(install, self.rep_user, [(self.dana, 'closer', 50.0)])
        self.assertIn('closer', str(only_second.exception).lower())
        self._set_line(install, self.rep_user, [(self.ben, 'deal_owner', 80.0)])
        self.assertIsNone(service('attribution.participants').check_participants(order, install))

"""Acceptance tests of EMPTY-32 (attribution by precedence, split credit, line splits, handover, linked POS/Sales).

Requirements: BR-SAP-0003, FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, FR-SAP-0024, FR-SAP-0034
Scenarios: SC-SAP-0020-1, SC-SAP-0021-1, SC-SAP-0022-1, SC-SAP-0024-1, SC-SAP-0034-1

Names the design leaves open (decided here, in the module note):
- incentive.attribution fields: source_model, source_id, line_id (the order line, optional),
  employee_id, role_id, share_percent, origin (explicit, salesperson, cashier, store_default), state;
  sale.order and sale.order.line carry incentive_participant_ids (incentive.attribution, origin explicit);
- services.attribution.capture.capture(env, record, version) returns the attributions it stored
  (a recordset, or a list of them); entering shares over the cap or in a role the plan does not allow is a
  ValidationError whose text says 'over the cap by 10%' or names the role, raised when the participants are
  saved or, at the latest, by capture;
- the handover of a salesperson is written to the order's chatter (both names) and to an
  incentive.audit.event on the order;
- a REP reads attributions of own orders only: another rep's read raises AccessError.
The store-default step of the precedence needs a pos.config field the design does not name: it is not tested here.
The tab 'Incentive credit' of the sales order is a view step the build covers.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common_m2 import M, M2Common, rid, service


class AttributionCommon(M2Common):

    def _role(self, code):
        return self.env.ref('%s.role_%s' % (M, code))

    def _precedence(self, *sources):
        return [Command.clear()] + [
            Command.create({'sequence': 10 * (i + 1), 'source': source}) for i, source in enumerate(sources)]

    def _sales_version(self, *sources, **terms):
        values = dict(milestone='so_confirmed', basis='order_amount', budget_amount=100000.0,
                      split_cap_percent=100.0, precedence_ids=self._precedence(*(sources or (
                          'explicit', 'salesperson', 'cashier'))))
        values.update(terms)
        return self._plan('sales_rep', [self._flat(2.0)], **values)

    def _pos_version(self, *sources, **terms):
        values = dict(milestone='pos_paid', basis='order_amount', budget_amount=100000.0,
                      split_cap_percent=100.0, precedence_ids=self._precedence(*(sources or (
                          'explicit', 'salesperson', 'cashier'))))
        values.update(terms)
        return self._plan('cashier', [self._flat(2.0)], **values)

    def _participant(self, employee, code, share):
        return Command.create({'employee_id': employee.id, 'role_id': self._role(code).id, 'share_percent': share})

    def _order(self, user=None, lines=1, price=1000.0):
        product = self._product('Credited item %s' % price, price)
        return self._sale_order(user or self.rep_user, [(product, 1, price, 0.0, 0.0)] * lines)

    def _capture(self, record, version):
        return service('attribution.capture').capture(self.env, record, version)

    def _shares(self, attributions):
        return {a.employee_id: a.share_percent for a in attributions}


@tagged('post_install', '-at_install')
class TestCaptureAcceptance(AttributionCommon):
    """Requirements: FR-SAP-0020. Scenario: SC-SAP-0020-1."""

    def test_fallback_to_the_cashier_gives_full_credit_and_a_snapshot(self):
        version = self._pos_version('explicit', 'salesperson', 'cashier')
        order = self._pos_order(self.anna, [(self._product('Till item', 100.0), 1, 0.0)])
        credited = self._capture(order, version)
        self.assertEqual(len(credited), 1)
        credit = credited[0]
        self.assertEqual((credit.employee_id, credit.share_percent), (self.anna, 100.0))
        self.assertEqual(credit.role_id, self._role('pos_cashier'))
        self.assertEqual(credit.origin, 'cashier')
        self.assertTrue(credit.exists(), 'the snapshot is stored')

    def test_explicit_participants_win_over_the_salesperson(self):
        version = self._sales_version()
        order = self._order()
        order.incentive_participant_ids = [
            self._participant(self.ben, 'deal_owner', 60.0), self._participant(self.rep2_emp, 'closer', 40.0)]
        credited = self._capture(order, version)
        self.assertEqual(self._shares(credited), {self.ben: 60.0, self.rep2_emp: 40.0})
        self.assertEqual({a.origin for a in credited}, {'explicit'})

    def test_salesperson_of_the_order_is_credited_without_participants(self):
        version = self._sales_version()
        order = self._order()
        credited = self._capture(order, version)
        self.assertEqual(self._shares(credited), {self.ben: 100.0})
        self.assertEqual(credited[0].origin, 'salesperson')

    def test_cashier_is_used_when_the_order_has_no_salesperson(self):
        version = self._pos_version('salesperson', 'cashier')
        order = self._pos_order(self.anna, [(self._product('Cashier item', 100.0), 1, 0.0)])
        credited = self._capture(order, version)
        self.assertEqual(self._shares(credited), {self.anna: 100.0})
        self.assertEqual(credited[0].origin, 'cashier')

    def test_capturing_twice_stores_the_credit_once(self):
        version = self._sales_version()
        order = self._order()
        self._capture(order, version)
        self._capture(order, version)
        stored = self.env['incentive.attribution'].search([
            ('source_model', '=', 'sale.order'), ('source_id', '=', order.id)])
        self.assertEqual(len(stored), 1)

    def test_a_rep_reads_the_credit_of_own_orders_only(self):
        version = self._sales_version()
        order = self._order(self.rep_user)
        credit = self._capture(order, version)[0]
        self.assertEqual(credit.with_user(self.rep_user).read(['share_percent'])[0]['share_percent'], 100.0)
        with self.assertRaises(AccessError):
            credit.with_user(self.rep2_user).read(['share_percent'])


@tagged('post_install', '-at_install')
class TestSplitRulesAcceptance(AttributionCommon):
    """Requirements: FR-SAP-0021, FR-SAP-0022, BR-SAP-0003. Scenarios: SC-SAP-0021-1, SC-SAP-0022-1."""

    def _split_version(self, **terms):
        roles = self._role('deal_owner') | self._role('assisted_by')
        return self._sales_version(allowed_role_ids=[Command.set(roles.ids)], **terms)

    def _enter(self, order, version, parts):
        order.incentive_participant_ids = [self._participant(*part) for part in parts]
        return self._capture(order, version)

    def test_shares_over_the_cap_are_refused_showing_the_excess(self):
        version = self._split_version()
        order = self._order()
        with self.assertRaises(ValidationError) as caught:
            self._enter(order, version, [(self.ben, 'deal_owner', 70.0), (self.rep2_emp, 'assisted_by', 40.0)])
        message = str(caught.exception)
        self.assertIn('10%', message)
        self.assertIn('cap', message)

    def test_shares_within_the_cap_are_saved(self):
        version = self._split_version()
        order = self._order()
        credited = self._enter(order, version, [(self.ben, 'deal_owner', 70.0), (self.rep2_emp, 'assisted_by', 30.0)])
        self.assertEqual(self._shares(credited), {self.ben: 70.0, self.rep2_emp: 30.0})
        self.assertLessEqual(sum(a.share_percent for a in credited), 100.0)

    def test_a_lower_cap_is_applied(self):
        version = self._split_version(split_cap_percent=80.0)
        order = self._order()
        with self.assertRaises(ValidationError) as caught:
            self._enter(order, version, [(self.ben, 'deal_owner', 50.0), (self.rep2_emp, 'assisted_by', 40.0)])
        self.assertIn('10%', str(caught.exception))

    def test_a_role_the_plan_does_not_allow_is_refused_naming_the_role(self):
        version = self._split_version()
        order = self._order()
        with self.assertRaises(ValidationError) as caught:
            self._enter(order, version, [(self.ben, 'deal_owner', 50.0), (self.rep2_emp, 'closer', 50.0)])
        self.assertIn('Closer', str(caught.exception))

    def test_service_line_goes_to_another_employee(self):
        version = self._split_version(line_level_split=True)
        phone, install = self._product('Phone', 800.0), self._product('Installation', 200.0)
        order = self._sale_order(self.rep_user, [(phone, 1, 800.0, 0.0, 0.0), (install, 1, 200.0, 0.0, 0.0)])
        phone_line, install_line = order.order_line.sorted('id')
        phone_line.incentive_participant_ids = [self._participant(self.ben, 'deal_owner', 100.0)]
        install_line.incentive_participant_ids = [self._participant(self.rep2_emp, 'deal_owner', 100.0)]
        credited = self._capture(order, version)
        by_line = {rid(a.line_id): a.employee_id for a in credited}
        self.assertEqual(by_line, {phone_line.id: self.ben, install_line.id: self.rep2_emp})

    def test_a_line_without_its_own_split_uses_the_order_split(self):
        version = self._split_version(line_level_split=True)
        phone, install = self._product('Phone B', 800.0), self._product('Installation B', 200.0)
        order = self._sale_order(self.rep_user, [(phone, 1, 800.0, 0.0, 0.0), (install, 1, 200.0, 0.0, 0.0)])
        phone_line, install_line = order.order_line.sorted('id')
        order.incentive_participant_ids = [self._participant(self.ben, 'deal_owner', 100.0)]
        install_line.incentive_participant_ids = [self._participant(self.rep2_emp, 'deal_owner', 100.0)]
        credited = self._capture(order, version)
        employees_on_phone = {a.employee_id for a in credited if rid(a.line_id) in (phone_line.id, False)}
        self.assertIn(self.ben, employees_on_phone)
        self.assertNotIn(self.rep2_emp, employees_on_phone)
        self.assertIn(self.rep2_emp, {a.employee_id for a in credited if rid(a.line_id) == install_line.id})

    def test_line_participants_are_ignored_when_the_plan_has_no_line_level_split(self):
        version = self._split_version(line_level_split=False)
        order = self._order()
        order.order_line.incentive_participant_ids = [self._participant(self.rep2_emp, 'deal_owner', 100.0)]
        credited = self._capture(order, version)
        self.assertNotIn(self.rep2_emp, {a.employee_id for a in credited})


@tagged('post_install', '-at_install')
class TestHandoverLinkedAcceptance(AttributionCommon):
    """Requirements: FR-SAP-0024, FR-SAP-0034. Scenarios: SC-SAP-0024-1, SC-SAP-0034-1."""

    def _linked(self):
        """Sales order S001 of 1000.00 and a paid POS order whose lines settle it."""
        sale = self._order(price=1000.0)
        product = sale.order_line.product_id
        pos = self._pos_order(self.anna, [(product, 1, 0.0)])
        for line, sale_line in zip(pos.lines, sale.order_line):
            line.write({'sale_order_origin_id': sale.id, 'sale_order_line_id': sale_line.id})
        return sale, pos

    def test_plan_counting_confirmed_orders_credits_the_sales_order_only(self):
        version = self._sales_version('salesperson', 'cashier')
        sale, pos = self._linked()
        self.assertEqual(len(self._capture(sale, version)), 1)
        self.assertEqual(len(self._capture(pos, version)), 0, 'no credit on the POS lines of the same sale')

    def test_plan_counting_paid_pos_orders_credits_the_pos_order_only(self):
        version = self._pos_version('salesperson', 'cashier')
        sale, pos = self._linked()
        self.assertEqual(len(self._capture(pos, version)), 1)
        self.assertEqual(len(self._capture(sale, version)), 0)

    def test_handover_is_logged_and_the_new_salesperson_is_credited(self):
        version = self._sales_version('explicit', 'salesperson')
        order = self._order(self.rep_user)
        order.user_id = self.rep2_user
        self.env.flush_all()
        text = ' '.join(order.message_ids.mapped('body'))
        for user, employee in ((self.rep_user, self.ben), (self.rep2_user, self.rep2_emp)):
            self.assertTrue(user.name in text or employee.name in text, 'the log names %s' % user.name)
        events = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'sale.order'), ('res_id', '=', order.id)])
        self.assertTrue(events, 'the handover is audited with its time')
        credited = self._capture(order, version)
        self.assertEqual(self._shares(credited), {self.rep2_emp: 100.0})

    def test_explicit_participants_survive_a_handover(self):
        version = self._sales_version('explicit', 'salesperson')
        order = self._order(self.rep_user)
        order.incentive_participant_ids = [self._participant(self.ben, 'deal_owner', 100.0)]
        order.user_id = self.rep2_user
        self.assertEqual(self._shares(self._capture(order, version)), {self.ben: 100.0})

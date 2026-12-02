"""Rule simulator: results, no earning written, access.

Requirements: FR-SAP-0018
"""
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import Form, tagged

from ..common_m2 import M2Common


@tagged('post_install', '-at_install')
class TestSimulator(M2Common):
    """Requirements: FR-SAP-0018, FR-SAP-0016."""

    def _run(self, version, lines):
        wizard = self.env['incentive.simulator.wizard'].with_user(self.adm).create({
            'version_id': version.id, 'line_ids': [Command.create(line) for line in lines]})
        wizard.action_simulate()
        return wizard.line_ids.sorted('id')

    def test_stacking_group_pays_only_the_first_rule(self):
        version = self._testing_version([
            self._flat(2.0, name='First', stacking_group='g'), self._flat(5.0, name='Second', stacking_group='g')],
            budget_amount=10.0)
        line, = self._run(version, [{'channel': 'pos', 'base_amount': 100.0}])
        self.assertEqual(line.matched_rule_ids.mapped('name'), ['First'])
        self.assertIn('Second', line.skipped_text)
        self.assertEqual(line.amount, 2.0)

    def test_attribution_names_the_employee(self):
        version = self._testing_version([self._flat(2.0)], budget_amount=10.0)
        line, = self._run(version, [{'channel': 'pos', 'base_amount': 100.0, 'employee_id': self.anna.id}])
        self.assertIn('Anna Cashier', line.attribution_text)

    def test_test_on_a_dimension_beyond_a_sample_line_is_skipped_with_a_reason(self):
        rule = self._flat(2.0, name='Customer rule', conditions=[
            {'node_type': 'leaf', 'dimension': 'partner', 'operator': 'in', 'partner_ids': [Command.set(self.customer.ids)]}])
        version = self._testing_version([rule], budget_amount=10.0)
        line, = self._run(version, [{'channel': 'pos', 'base_amount': 100.0}])
        self.assertIn('cannot be tested', line.skipped_text)

    def test_supervisor_cannot_open_a_line(self):
        version = self._testing_version([self._flat(2.0)], budget_amount=10.0)
        wizard = self.env['incentive.simulator.wizard'].with_user(self.adm).create({'version_id': version.id})
        with self.assertRaises(AccessError):
            self.env['incentive.simulator.line'].with_user(self.sup).create({'wizard_id': wizard.id})

    def test_wizard_opens_in_the_dialog_with_the_version_and_a_line(self):
        """Requirements: FR-SAP-0018. A person fills the dialog as a form; the Simulate button is left to the screen review."""
        version = self._testing_version([self._flat(2.0)], budget_amount=1000.0)
        form = Form(self.env['incentive.simulator.wizard'].with_user(self.adm).with_context(
            default_version_id=version.id))
        with form.line_ids.new() as line:
            line.channel = 'pos'
            line.base_amount = 1234.56
        wizard = form.save()
        wizard.action_simulate()
        self.assertEqual(wizard.line_ids.amount, 24.69)

    def _picked_order_version(self, rules, **terms):
        return self._testing_version(rules, kind='sales_rep', milestone='so_confirmed', **terms)

    def test_rule_cap_limits_the_simulated_amount(self):
        """Requirements: FR-SAP-0018, FR-SAP-0015. A 2% rule capped at 300 on 20,000 shows 300, not 400."""
        rule = dict(self._flat(2.0, name='Capped'), rule_cap_amount=300.0)
        version = self._testing_version([rule], budget_amount=100000.0)
        first, second = self._run(version, [{'channel': 'pos', 'base_amount': 20000.0}] * 2)
        self.assertEqual(first.amount, 300.0)
        self.assertIn('capped', first.detail_text)
        self.assertEqual(second.amount, 0.0, 'the cap is shared by the sample lines of one run')

    def test_budget_limits_the_simulated_amount(self):
        version = self._testing_version([self._flat(2.0)], budget_amount=100.0)
        line, = self._run(version, [{'channel': 'pos', 'base_amount': 20000.0}])
        self.assertEqual(line.amount, 100.0)

    def test_person_cap_limits_the_simulated_amount(self):
        version = self._testing_version([self._flat(2.0)], budget_amount=100000.0, cap_amount=50.0)
        line, = self._run(version, [{'channel': 'pos', 'base_amount': 20000.0, 'employee_id': self.anna.id}])
        self.assertEqual(line.amount, 50.0)

    def test_picked_order_is_judged_line_by_line(self):
        """Requirements: FR-SAP-0018, BR-SAP-0002. A phone and a tablet: only the phone earns under 'Phones'."""
        rule = dict(self._flat(2.0, name='Phones 2'), conditions=[self._category_condition(self.phones)])
        version = self._picked_order_version([rule], budget_amount=100000.0)
        phone, tablet = self._product('Phone', 1000.0), self._product('Tablet', 500.0)
        phone.categ_id, tablet.categ_id = self.phones, self.tablets
        for items in ([(phone, 1, 1000.0, 0.0, 0.0), (tablet, 1, 500.0, 0.0, 0.0)],
                      [(tablet, 1, 500.0, 0.0, 0.0), (phone, 1, 1000.0, 0.0, 0.0)]):
            order = self._sale_order(self.rep_user, items)
            line, = self._run(version, [{'sale_order_id': order.id}])
            self.assertEqual(line.amount, 20.0)
            self.assertEqual(line.matched_rule_ids.mapped('name'), ['Phones 2'])

    def test_picked_order_is_converted_to_the_plan_currency(self):
        """Requirements: FR-SAP-0018, BR-SAP-0005. An order in another currency is judged in the plan's."""
        version = self._picked_order_version([self._flat(2.0)], budget_amount=100000.0)
        other = self.env['res.currency'].search([('id', '!=', version.currency_id.id)], limit=1)
        self.env['res.currency.rate'].create({
            'currency_id': other.id, 'rate': 2.0, 'name': '2000-01-01', 'company_id': version.company_id.id})
        order = self._sale_order(self.rep_user, [(self._product('Foreign', 1000.0), 1, 1000.0, 0.0, 0.0)])
        order.currency_id = other
        line, = self._run(version, [{'sale_order_id': order.id}])
        expected = order.currency_id._convert(
            order.order_line.price_subtotal, version.currency_id, version.company_id, order.date_order.date())
        self.assertEqual(line.base_amount, expected)

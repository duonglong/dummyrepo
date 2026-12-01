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
        version = self._testing_version([self._flat(2.0)], budget_amount=10.0)
        form = Form(self.env['incentive.simulator.wizard'].with_user(self.adm).with_context(
            default_version_id=version.id))
        with form.line_ids.new() as line:
            line.channel = 'pos'
            line.base_amount = 1234.56
        wizard = form.save()
        wizard.action_simulate()
        self.assertEqual(wizard.line_ids.amount, 24.69)

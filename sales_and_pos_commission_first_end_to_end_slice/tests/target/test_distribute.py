"""The distribute service and the Distribute dialog.

Requirements: FR-SAP-0002
"""
from datetime import date
from decimal import Decimal

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.target import distribute as service

from ..test_distribute_templates_acceptance import DistributeCommon


@tagged('post_install', '-at_install')
class TestDistribute(DistributeCommon):
    """Requirements: FR-SAP-0002."""

    def _form(self, parent, method, rows):
        """Fill the dialog as a person does; Form presses no button, the Distribute button stays for the screen review."""
        action = self.env['ir.actions.act_window']._for_xml_id(
            'sales_and_pos_commission_first_end_to_end_slice.incentive_target_distribute_wizard_action')
        form = Form(self.env['incentive.target.distribute.wizard'].with_user(self.adm).with_context(
            default_target_id=parent.id), view='sales_and_pos_commission_first_end_to_end_slice.'
            'incentive_target_distribute_wizard_view_form')
        self.assertEqual(action['target'], 'new')
        form.method = method
        for row in rows:
            with form.line_ids.new() as line:
                line.employee_id = row['employee']
                if 'weight' in row:
                    line.weight = row['weight']
                if 'value' in row:
                    line.value = row['value']
        return form.save()

    def test_dialog_equal_split_sums_to_the_parent(self):
        parent = self._parent(100.0)
        wizard = self._form(parent, 'equal', [{'employee': e} for e in self.cashiers])
        wizard.action_distribute()
        children = self.env['incentive.target'].search([('parent_id', '=', parent.id)])
        self.assertEqual(sorted(children.mapped('target_amount')), [33.33, 33.33, 33.34])

    def test_dialog_manual_difference_is_shown_before_saving(self):
        parent = self._parent(100.0)
        wizard = self._form(parent, 'manual', [
            {'employee': self.anna, 'value': 50.0}, {'employee': self.ben, 'value': 40.0}])
        self.assertEqual(wizard.difference, 10.0)
        with self.assertRaisesRegex(UserError, '10.00'):
            wizard.action_distribute()

    def test_weights_adding_to_zero_are_refused(self):
        parent = self._parent(100.0)
        wizard = self._form(parent, 'weighted', [{'employee': self.anna, 'weight': 0.0}])
        with self.assertRaises(UserError):
            wizard.action_distribute()

    def test_no_employee_is_refused(self):
        parent = self._parent(100.0)
        wizard = self._form(parent, 'equal', [])
        with self.assertRaises(UserError):
            wizard.action_distribute()

    def test_rounding_difference_goes_to_the_largest_weight(self):
        parts = service.calc_distribute.distribute(
            Decimal('100.00'), [Decimal('1'), Decimal('2'), Decimal('1')], Decimal('0.01'))
        self.assertEqual(sum(parts), Decimal('100.00'))
        self.assertEqual(parts[1], Decimal('50.00'))

    def test_previous_period_of_a_month_is_the_calendar_month_before(self):
        parent = self._parent(100.0)
        self.assertEqual(service.previous_period(parent), (date(2026, 11, 1), date(2026, 11, 30)))

    def test_historical_without_actuals_is_refused(self):
        parent = self._parent(100.0)
        wizard = self._form(parent, 'historical', [{'employee': self.anna}, {'employee': self.ben}])
        with self.assertRaises(UserError):
            wizard.action_distribute()

    def test_distributing_twice_is_refused(self):
        parent = self._parent(100.0)
        self._form(parent, 'equal', [{'employee': self.anna}, {'employee': self.ben}]).action_distribute()
        wizard = self._form(parent, 'equal', [{'employee': self.anna}, {'employee': self.ben}])
        with self.assertRaises(UserError):
            wizard.action_distribute()
        children = self.env['incentive.target'].search([('parent_id', '=', parent.id)])
        self.assertEqual(sum(children.mapped('target_amount')), 100.0)

    def test_historical_counts_only_the_actuals_of_the_parent_measure(self):
        parent = self._parent(100.0)
        previous = service.previous_period(parent)
        other = [m for m, _label in parent._fields['measure'].selection if m != parent.measure][0]
        for measure, amount in ((parent.measure, 10.0), (other, 1000.0)):
            target = self.env['incentive.target'].create({
                'name': 'Past %s' % measure, 'company_id': self.company.id, 'level': 'employee',
                'employee_id': self.anna.id, 'measure': measure, 'period_type': parent.period_type,
                'date_from': previous[0], 'date_to': previous[1], 'target_amount': 50.0,
                'currency_id': self.currency.id})
            target.action_publish()
            assignment = target.assignment_ids[:1] or self.env['incentive.target.assignment'].create({
                'target_id': target.id, 'assignee_type': 'employee', 'employee_id': self.anna.id,
                'date_from': previous[0], 'date_to': previous[1]})
            self.env.flush_all()
            self.env.cr.execute(
                'UPDATE incentive_target_assignment SET actual_amount = %s WHERE id = %s', (amount, assignment.id))
            assignment.invalidate_recordset()
        weights = service.historical_weights(parent, self.anna + self.ben)
        self.assertEqual(weights, [Decimal('10'), Decimal('0')])

    def test_other_users_cannot_use_the_dialog(self):
        parent = self._parent(100.0)
        for user in (self.cashier_user, self.sup, self.reviewer):
            with self.assertRaises(AccessError):
                self.env['incentive.target.distribute.wizard'].with_user(user).create({
                    'target_id': parent.id, 'line_ids': [Command.create({'employee_id': self.anna.id})]})

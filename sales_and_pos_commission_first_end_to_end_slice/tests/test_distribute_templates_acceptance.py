"""Acceptance tests of EMPTY-29 (target templates and the distribute wizard).

Requirements: FR-SAP-0002, FR-SAP-0003
Scenarios: SC-SAP-0002-1, SC-SAP-0003-1

Names the design leaves open (decided here, in the module note):
- the wizard incentive.target.distribute.wizard has target_id (the parent), method (equal, weighted,
  historical, manual) and line_ids (incentive.target.distribute.line: employee_id, weight, value);
  action_distribute() creates one child target per line (parent_id, employee_id, target_amount) and
  refuses a manual total that differs from the parent with the difference in the message ('10.00');
- incentive.target.template has name, kind and line_ids (level, measure, value); the template is applied
  with template.apply(date_from, date_to, pos_config=, employees=) which returns the draft targets;
  applying it a second time to the same period either refuses or creates nothing new.
The wizard and the Apply template button are driven through create() and the methods: the form steps
(the design names no field of the dialogs) are left to the build and its screen check.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common_m2 import M2Common


class DistributeCommon(M2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cashiers = [cls.anna, cls.ben, cls.rep2_emp]

    def _parent(self, value=100.0, name='Downtown December', date_from=date(2026, 12, 1),
                date_to=date(2026, 12, 31), publish=False):
        target = self.env['incentive.target'].create({
            'name': name, 'company_id': self.company.id, 'level': 'store', 'pos_config_id': self.config.id,
            'measure': 'amount', 'period_type': 'month', 'date_from': date_from, 'date_to': date_to,
            'target_amount': value, 'currency_id': self.currency.id})
        if publish:
            target.action_publish()
        return target

    def _distribute(self, parent, method, lines):
        wizard = self.env['incentive.target.distribute.wizard'].with_user(self.adm).create({
            'target_id': parent.id, 'method': method,
            'line_ids': [Command.create(line) for line in lines]})
        wizard.action_distribute()
        return self.env['incentive.target'].search([('parent_id', '=', parent.id)])


@tagged('post_install', '-at_install')
class TestDistributeAcceptance(DistributeCommon):
    """Requirements: FR-SAP-0002. Scenario: SC-SAP-0002-1."""

    def test_equal_split_puts_the_rounding_difference_on_one_child(self):
        parent = self._parent(100.0)
        children = self._distribute(parent, 'equal', [{'employee_id': e.id} for e in self.cashiers])
        self.assertEqual(sorted(children.mapped('target_amount'), reverse=True), [33.34, 33.33, 33.33])
        self.assertEqual(round(sum(children.mapped('target_amount')), 2), 100.0)
        self.assertEqual(children.mapped('employee_id'), self.anna | self.ben | self.rep2_emp)

    def test_children_keep_the_measure_and_period_of_the_parent(self):
        parent = self._parent(100.0)
        children = self._distribute(parent, 'equal', [{'employee_id': e.id} for e in self.cashiers])
        for child in children:
            self.assertEqual((child.measure, child.period_type, child.date_from, child.date_to, child.state),
                             ('amount', 'month', date(2026, 12, 1), date(2026, 12, 31), 'draft'))

    def test_weighted_split_one_to_two(self):
        parent = self._parent(90.0)
        children = self._distribute(parent, 'weighted', [
            {'employee_id': self.anna.id, 'weight': 1.0}, {'employee_id': self.ben.id, 'weight': 2.0}])
        by_employee = {c.employee_id: c.target_amount for c in children}
        self.assertEqual(by_employee, {self.anna: 30.0, self.ben: 60.0})

    def test_historical_split_follows_the_previous_period_shares(self):
        for employee, value, actual in ((self.anna, 300.0, 300.0), (self.ben, 100.0, 100.0)):
            previous = self.env['incentive.target'].create({
                'name': 'Nov %s' % employee.name, 'company_id': self.company.id, 'level': 'employee',
                'employee_id': employee.id, 'measure': 'amount', 'period_type': 'month',
                'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30),
                'target_amount': value, 'currency_id': self.currency.id})
            previous.action_publish()
            assignment = previous.assignment_ids.filtered(lambda a: a.employee_id == employee)[:1] or \
                self.env['incentive.target.assignment'].create({
                    'target_id': previous.id, 'assignee_type': 'employee', 'employee_id': employee.id,
                    'date_from': date(2026, 11, 1), 'date_to': date(2026, 11, 30)})
            self.env.cr.execute(
                'UPDATE incentive_target_assignment SET actual_amount = %s WHERE id = %s', (actual, assignment.id))
            assignment.invalidate_recordset()
        parent = self._parent(100.0)
        children = self._distribute(parent, 'historical', [
            {'employee_id': self.anna.id}, {'employee_id': self.ben.id}])
        by_employee = {c.employee_id: c.target_amount for c in children}
        self.assertEqual(by_employee, {self.anna: 75.0, self.ben: 25.0})

    def test_manual_split_matching_the_parent_is_accepted(self):
        parent = self._parent(100.0)
        children = self._distribute(parent, 'manual', [
            {'employee_id': self.anna.id, 'value': 60.0}, {'employee_id': self.ben.id, 'value': 40.0}])
        self.assertEqual(sorted(children.mapped('target_amount')), [40.0, 60.0])

    def test_manual_split_not_matching_the_parent_is_refused_showing_the_difference(self):
        parent = self._parent(100.0)
        with self.assertRaises(UserError) as caught:
            self._distribute(parent, 'manual', [
                {'employee_id': self.anna.id, 'value': 50.0}, {'employee_id': self.ben.id, 'value': 40.0}])
        self.assertIn('10.00', str(caught.exception))
        self.assertFalse(self.env['incentive.target'].search([('parent_id', '=', parent.id)]),
                         'a refused distribution creates no child')

    def test_manual_split_over_the_parent_shows_the_difference_too(self):
        parent = self._parent(100.0)
        with self.assertRaises(UserError) as caught:
            self._distribute(parent, 'manual', [
                {'employee_id': self.anna.id, 'value': 70.0}, {'employee_id': self.ben.id, 'value': 40.0}])
        self.assertIn('10.00', str(caught.exception))


@tagged('post_install', '-at_install')
class TestTemplatesAcceptance(DistributeCommon):
    """Requirements: FR-SAP-0003. Scenario: SC-SAP-0003-1."""

    def _template(self, user=None):
        return self.env['incentive.target.template'].with_user(user or self.adm).create({
            'name': 'Cashier monthly', 'kind': 'role',
            'line_ids': [Command.create({'level': 'employee', 'measure': 'amount', 'value': 8000.0})]})

    def _four(self):
        extra = self._employee('Dana Cashier')
        return [self.anna, self.ben, self.rep2_emp, extra]

    def test_apply_creates_one_draft_target_per_cashier(self):
        template = self._template()
        employees = self._four()
        targets = template.apply(date(2027, 1, 1), date(2027, 1, 31), pos_config=self.config,
                                 employees=self.env['hr.employee'].browse([e.id for e in employees]))
        self.assertEqual(len(targets), 4)
        found = self.env['incentive.target'].search([
            ('date_from', '=', date(2027, 1, 1)), ('date_to', '=', date(2027, 1, 31)),
            ('employee_id', 'in', [e.id for e in employees])])
        self.assertEqual(len(found), 4)
        for target in found:
            self.assertEqual((target.target_amount, target.state, target.measure), (8000.0, 'draft', 'amount'))

    def test_applying_never_publishes(self):
        template = self._template()
        targets = template.apply(date(2027, 1, 1), date(2027, 1, 31), pos_config=self.config,
                                 employees=self.anna | self.ben)
        self.assertFalse(targets.filtered(lambda t: t.state != 'draft'))

    def test_applying_twice_does_not_duplicate_targets(self):
        template = self._template()
        employees = self.anna | self.ben
        template.apply(date(2027, 1, 1), date(2027, 1, 31), pos_config=self.config, employees=employees)
        try:
            template.apply(date(2027, 1, 1), date(2027, 1, 31), pos_config=self.config, employees=employees)
        except UserError:
            pass    # refusing the second application is allowed
        found = self.env['incentive.target'].search([
            ('date_from', '=', date(2027, 1, 1)), ('employee_id', 'in', employees.ids)])
        self.assertEqual(len(found), 2, 'either refused or idempotent: never doubled')

    def test_non_admin_cannot_create_a_template(self):
        for user in (self.cashier_user, self.sup, self.reviewer):
            with self.assertRaises(AccessError):
                self._template(user)

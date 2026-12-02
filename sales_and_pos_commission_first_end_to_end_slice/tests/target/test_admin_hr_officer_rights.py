"""Incentive administrators hold the HR officer rights of the Employees app.

Requirements: FR-SAP-074
Scenario: SC-SAP-074-01

Ida holds only the incentive administrator group; nothing in these tests links hr.group_hr_user to her.
The Form helper fills the Distribute and Apply template dialogs (fields and view of the design); the
buttons (Distribute, Apply) are pressed by calling the action method after the save.
"""
from datetime import date

from odoo import Command
from odoo.tests import Form, tagged

from ..common_engine import M, service
from ..test_distribute_templates_acceptance import DistributeCommon


@tagged('post_install', '-at_install')
class TestAdminHrOfficerRights(DistributeCommon):
    """Requirements: FR-SAP-074. Scenario: SC-SAP-074-01."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ida = cls._user('inc_ida', 'admin')
        cls.tom = cls._employee('Tom Cashier')

    def _ida_form_distribute(self, parent, employees):
        form = Form(self.env['incentive.target.distribute.wizard'].with_user(self.ida).with_context(
            default_target_id=parent.id),
            view='%s.incentive_target_distribute_wizard_view_form' % M)
        form.method = 'equal'
        for employee in employees:
            with form.line_ids.new() as line:
                line.employee_id = employee
        return form.save()

    def test_a_user_given_the_admin_group_holds_the_hr_officer_group(self):
        """Scenario 'Rights come with the group'."""
        user = self.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Newly Admin', 'login': 'newly_admin', 'email': 'newly@example.com',
            'company_ids': [Command.set(self.company.ids)], 'company_id': self.company.id,
            'group_ids': [Command.set([self.env.ref('%s.group_incentive_admin' % M).id])]})
        self.assertTrue(user.has_group('hr.group_hr_user'))
        self.assertTrue(self.ida.has_group('hr.group_hr_user'))

    def test_admin_group_adds_no_approval_group(self):
        """The implication adds the HR officer group only, no incentive reviewer or manager right."""
        self.assertTrue(self.ida.has_group('hr.group_hr_user'))
        self.assertFalse(self.ida.has_group('%s.group_incentive_reviewer' % M))
        self.assertFalse(self.ida.has_group('%s.group_incentive_sales_manager' % M))

    def test_ida_searches_employee_anna_in_the_picker(self):
        """Scenario 1: Ida searches the employee 'Anna' and Anna is offered."""
        found = self.env['hr.employee'].with_user(self.ida).search([('name', 'ilike', 'Anna')])
        self.assertEqual(found.mapped('name'), ['Anna Cashier'])
        found.check_access('read')  # the employee record itself is readable, not only its public card
        self.assertIn(self.anna.id, [row[0] for row in self.env['hr.employee'].with_user(self.ida).name_search('Anna')])

    def test_ida_distributes_a_store_target_of_3000_to_anna_and_tom(self):
        """Scenario 1: Ida adds Anna and Tom as children; two child targets sum to 3000.00."""
        parent = self._parent(3000.0, name='Downtown March', date_from=date(2027, 3, 1), date_to=date(2027, 3, 31))
        wizard = self._ida_form_distribute(parent, self.anna | self.tom)
        wizard.action_distribute()
        children = self.env['incentive.target'].search([('parent_id', '=', parent.id)])
        self.assertEqual(children.employee_id, self.anna | self.tom)
        self.assertEqual(sorted(children.mapped('target_amount')), [1500.0, 1500.0])
        self.assertEqual(round(sum(children.mapped('target_amount')), 2), 3000.0)

    def test_ida_applies_a_cashier_template_picking_tom(self):
        """Scenario 2: Ida applies a template picking employee Tom; a draft target is created for Tom."""
        template = self.env['incentive.target.template'].with_user(self.ida).create({
            'name': 'Cashier', 'kind': 'season',
            'line_ids': [Command.create({'level': 'employee', 'measure': 'amount', 'value': 8000.0})]})
        form = Form(self.env['incentive.target.apply.template.wizard'].with_user(self.ida))
        form.template_id = template
        form.date_from = date(2027, 2, 1)
        form.date_to = date(2027, 2, 28)
        form.employee_ids.add(self.tom)
        result = form.save().action_apply()
        targets = self.env['incentive.target'].search(result['domain'])
        self.assertEqual(targets.employee_id, self.tom)
        self.assertEqual(targets.mapped('state'), ['draft'])
        self.assertEqual(len(targets), 1)

    def test_employee_of_another_company_is_not_offered(self):
        """Scenario 'Other company still hidden': Zoe of company B is not offered to Ida allowed only in company A."""
        company_b = self.env['res.company'].create({'name': 'Company B incentive'})
        zoe = self.env['hr.employee'].create({'name': 'Zoe Other', 'company_id': company_b.id})
        self.assertEqual(self.ida.company_ids, self.company)
        employees = self.env['hr.employee'].with_user(self.ida).with_context(allowed_company_ids=[self.company.id])
        self.assertNotIn(zoe, employees.search([('name', 'ilike', 'Zoe')]))
        self.assertNotIn(zoe.id, [row[0] for row in employees.name_search('Zoe')])
        # the same search does reach the employees of her own company: she holds the HR officer rights
        self.assertEqual(employees.search([('name', 'ilike', 'Anna')]).mapped('name'), ['Anna Cashier'])

    def test_ida_cannot_approve_a_plan_version_she_authored(self):
        """Scenario 'No approval right comes with it': Ida holds the HR officer rights and her approval is refused."""
        self.assertTrue(self.ida.has_group('hr.group_hr_user'))
        plan = self.env['incentive.plan'].with_user(self.ida).create({
            'name': 'Ida plan', 'company_id': self.company.id, 'owner_id': self.ida.id,
            'template_kind': 'cashier', 'currency_id': self.currency.id})
        version = plan.version_ids.sorted('number')[:1]
        version.rule_ids.unlink()
        version.with_user(self.ida).write({
            'date_start': date(2026, 1, 1), 'recovery_method': 'carry_forward',
            'milestone': 'pos_paid', 'basis': 'order_amount'})
        self.env['incentive.rule'].create(dict({'version_id': version.id, 'priority': 10}, **self._flat(5)))
        version.with_user(self.ida).action_submit_testing()
        refusal = service('base.exceptions').IncentiveRefusal
        with self.assertRaises(refusal):
            version.with_user(self.ida).action_approve()
        self.assertEqual(version.state, 'testing')

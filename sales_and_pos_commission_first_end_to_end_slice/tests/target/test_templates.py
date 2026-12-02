"""Target templates and the Apply template dialog.

Requirements: FR-SAP-0003
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, tagged

from ..test_distribute_templates_acceptance import DistributeCommon


@tagged('post_install', '-at_install')
class TestTemplates(DistributeCommon):
    """Requirements: FR-SAP-0003."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # an incentive administrator picks employees in the dialog, which needs the HR officer right
        cls.adm.write({'group_ids': [Command.link(cls.env.ref('hr.group_hr_user').id)]})

    def _template(self, lines):
        return self.env['incentive.target.template'].with_user(self.adm).create({
            'name': 'Mixed', 'kind': 'season', 'line_ids': [Command.create(line) for line in lines]})

    def test_applying_twice_is_idempotent(self):
        template = self._template([{'level': 'employee', 'measure': 'amount', 'value': 8000.0}])
        args = (date(2027, 1, 1), date(2027, 1, 31))
        first = template.apply(*args, pos_config=self.config, employees=self.anna | self.ben)
        second = template.apply(*args, pos_config=self.config, employees=self.anna | self.ben)
        self.assertEqual((len(first), len(second)), (2, 0))

    def test_store_line_needs_a_store(self):
        template = self._template([{'level': 'store', 'measure': 'amount', 'value': 5000.0}])
        with self.assertRaises(UserError):
            template.apply(date(2027, 1, 1), date(2027, 1, 31))
        targets = template.apply(date(2027, 1, 1), date(2027, 1, 31), pos_config=self.config)
        self.assertEqual((targets.pos_config_id, targets.period_type, targets.state), (self.config, 'month', 'draft'))

    def test_role_filters_the_employees(self):
        job = self.env['hr.job'].create({'name': 'Cashier'})
        self.anna.job_id = job
        template = self._template([{'level': 'employee', 'measure': 'amount', 'value': 10.0, 'role': job.id}])
        targets = template.apply(date(2027, 1, 1), date(2027, 1, 31), employees=self.anna | self.ben)
        self.assertEqual(targets.employee_id, self.anna)

    def test_dialog_creates_drafts(self):
        """The dialog is filled with Form; the Apply button is pressed in the screen review."""
        template = self._template([{'level': 'employee', 'measure': 'amount', 'value': 8000.0}])
        form = Form(self.env['incentive.target.apply.template.wizard'].with_user(self.adm))
        form.template_id = template
        form.date_from = date(2027, 2, 1)
        form.date_to = date(2027, 2, 28)
        form.employee_ids.add(self.anna)
        form.employee_ids.add(self.ben)
        result = form.save().action_apply()
        self.assertEqual(len(self.env['incentive.target'].search(result['domain'])), 2)

    def test_other_users_cannot_apply_a_template_in_the_dialog(self):
        template = self._template([{'level': 'employee', 'measure': 'amount', 'value': 1.0}])
        with self.assertRaises(AccessError):
            self.env['incentive.target.apply.template.wizard'].with_user(self.sup).create({
                'template_id': template.id, 'date_from': date(2027, 1, 1), 'date_to': date(2027, 1, 31)})

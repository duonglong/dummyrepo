"""Creation, access and views of targets and regions.

Requirements: FR-SAP-0001
"""
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from ..test_targets_acceptance import TargetCommon


@tagged('post_install', '-at_install')
class TestTargetCreate(TargetCommon):
    """Requirements: FR-SAP-0001."""

    @mute_logger('odoo.sql_db')
    def test_missing_measure_message(self):
        with self.assertRaisesRegex(ValidationError, 'measure is required'):
            self._store_target(measure=False)

    def test_store_level_needs_its_store(self):
        with self.assertRaises(ValidationError):
            self._store_target(pos_config_id=False)

    def test_period_cannot_end_before_it_starts(self):
        with self.assertRaises(ValidationError):
            self._store_target(date_from=date(2026, 12, 31), date_to=date(2026, 12, 1))

    def test_a_new_target_cannot_start_published(self):
        with self.assertRaises(UserError):
            self._store_target(state='published')
        with self.assertRaises(UserError):
            self._store_target(version_no=3)

    def test_state_cannot_be_written_outside_publish(self):
        target = self._store_target()
        with self.assertRaises(UserError):
            target.write({'state': 'published'})

    def test_copy_starts_a_fresh_draft_without_assignments(self):
        target = self._store_target()
        target.action_publish()
        self._assign(self._employee_target(self.anna, 'A', date(2026, 12, 1), date(2026, 12, 31)),
                     self.anna, date(2026, 12, 1), date(2026, 12, 31))
        copy = target.copy()
        self.assertEqual((copy.state, copy.version_no, copy.approver_id), ('draft', 1, self.env['res.users']))
        self.assertFalse(copy.assignment_ids)

    def test_form_saves_a_draft_store_target(self):
        form = Form(self.env['incentive.target'].with_user(self.adm).with_context(allowed_company_ids=[self.company.id]))
        form.name = 'Form target'
        form.level = 'store'
        form.pos_config_id = self.config
        form.measure = 'amount'
        form.date_from = date(2026, 12, 1)
        form.date_to = date(2026, 12, 31)
        form.target_amount = 50000.0
        target = form.save()
        self.assertEqual((target.state, target.currency_id), ('draft', self.currency))

    def test_published_target_cannot_be_deleted_but_archived(self):
        target = self._store_target()
        target.action_publish()
        with self.assertRaises(UserError):
            target.unlink()
        target.action_archive()
        self.assertFalse(target.active)

    def test_region_of_another_company_till_is_refused_on_write(self):
        other = self.env['res.company'].create({'name': 'Region Company B'})
        region = self.env['incentive.region'].create({'name': 'R', 'company_id': other.id})
        with self.assertRaises((UserError, ValidationError)):
            region.write({'pos_config_ids': [Command.set(self.config.ids)]})

    def test_access_of_roles(self):
        target = self._store_target()
        self.assertEqual(target.with_user(self.sup).name, target.name)
        with self.assertRaises(AccessError):
            target.with_user(self.sup).write({'name': 'x'})
        with self.assertRaises(AccessError):
            self.env['incentive.target'].with_user(self.mgr).create({})
        employee_target = self._employee_target(self.ben, 'Ben target', date(2026, 12, 1), date(2026, 12, 31))
        self.assertIn(employee_target, self.env['incentive.target'].with_user(self.rep_user).search([]))
        self.assertNotIn(employee_target, self.env['incentive.target'].with_user(self.cashier_user).search([]))

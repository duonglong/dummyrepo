"""Acceptance tests of EMPTY-28 (regions and targets: create, publish, revise, assign without overlap, prorate).

Requirements: FR-SAP-0001, FR-SAP-0004, FR-SAP-0005, FR-SAP-0006
Scenarios: SC-SAP-0001-1, SC-SAP-0004-1, SC-SAP-0005-1, SC-SAP-0006-1

Names the design leaves open (decided here, in the module note):
- incentive.target fields: name, company_id, plan_id, level, pos_config_id (store and till level),
  employee_id, measure, period_type, date_from, date_to, target_amount (the 'value'; the same name
  the other M2 tests use), currency_id, state (draft / published), version_no, approver_id, parent_id;
  action_publish() publishes it;
- services.target.publish.revise(target, new_value, effective_date, reason) creates the next
  version as a draft target of the same name with version_no + 1; publishing the old version makes
  it read-only (a write raises IncentiveRefusal);
- incentive.target.assignment: target_id, assignee_type, employee_id, date_from, date_to,
  allocation_percent (default 100), prorated_value; overlapping active assignments are allowed
  only when their allocations total 100.
The target form (Publish and Revise buttons) is a view step the build covers; the tests call the methods.
"""
from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

from .common_m2 import M2Common, service


class TargetCommon(M2Common):

    def _store_target(self, name='Downtown December', value=50000.0, **extra):
        values = {
            'name': name, 'company_id': self.company.id, 'level': 'store',
            'pos_config_id': self.config.id, 'measure': 'amount', 'period_type': 'month',
            'date_from': date(2026, 12, 1), 'date_to': date(2026, 12, 31),
            'target_amount': value, 'currency_id': self.currency.id}
        values.update(extra)
        return self.env['incentive.target'].create(values)

    def _employee_target(self, employee, name, date_from, date_to, value=3100.0, **extra):
        values = {
            'name': name, 'company_id': self.company.id, 'level': 'employee', 'employee_id': employee.id,
            'measure': 'amount', 'period_type': 'month', 'date_from': date_from, 'date_to': date_to,
            'target_amount': value, 'currency_id': self.currency.id}
        values.update(extra)
        return self.env['incentive.target'].create(values)

    def _assign(self, target, employee, date_from, date_to, allocation=100.0):
        return self.env['incentive.target.assignment'].create({
            'target_id': target.id, 'assignee_type': 'employee', 'employee_id': employee.id,
            'date_from': date_from, 'date_to': date_to, 'allocation_percent': allocation})


@tagged('post_install', '-at_install')
class TestTargetCreateAcceptance(TargetCommon):
    """Requirements: FR-SAP-0001. Scenario: SC-SAP-0001-1."""

    def test_store_monthly_amount_target_is_saved_in_draft(self):
        target = self._store_target()
        self.assertEqual(target.state, 'draft')
        self.assertEqual((target.level, target.measure, target.period_type), ('store', 'amount', 'month'))
        self.assertEqual(target.date_from, date(2026, 12, 1))
        self.assertEqual(target.date_to, date(2026, 12, 31))
        self.assertEqual(target.target_amount, 50000.0)
        self.assertEqual(target.currency_id, self.currency)

    @mute_logger('odoo.sql_db')
    def test_missing_measure_is_refused(self):
        with self.assertRaises(UserError) as caught:
            self._store_target(measure=False)
        self.assertIn('measure is required', str(caught.exception).lower())

    def test_region_groups_the_stores_of_its_company(self):
        region = self.env['incentive.region'].create({
            'name': 'North', 'company_id': self.company.id, 'pos_config_ids': [Command.set(self.config.ids)]})
        self.assertEqual(region.pos_config_ids, self.config)

    def test_region_with_a_till_of_another_company_is_refused(self):
        # The base classes of M2 define no second company: this test makes its own.
        company_b = self.env['res.company'].create({'name': 'Region Company B'})
        with self.assertRaises((UserError, ValidationError)):
            self.env['incentive.region'].create({
                'name': 'Mixed', 'company_id': company_b.id,
                'pos_config_ids': [Command.set(self.config.ids)]})


@tagged('post_install', '-at_install')
class TestTargetPublishAcceptance(TargetCommon):
    """Requirements: FR-SAP-0004. Scenario: SC-SAP-0004-1."""

    def test_publish_stores_the_version_and_the_approver(self):
        target = self._store_target()
        target.with_user(self.adm).action_publish()
        self.assertEqual(target.state, 'published')
        self.assertEqual(target.version_no, 1)
        self.assertEqual(target.approver_id, self.adm)

    def test_published_version_is_read_only(self):
        target = self._store_target()
        target.action_publish()
        with self.assertRaises(IncentiveRefusal):
            target.write({'target_amount': 1.0})
        self.assertEqual(target.target_amount, 50000.0)

    def test_revision_with_reason_creates_version_two_and_version_one_stays_read_only(self):
        target = self._store_target()
        target.action_publish()
        service('target.publish').revise(target, 45000.0, date(2026, 12, 15), 'Store closed for works')
        revision = self.env['incentive.target'].search([
            ('name', '=', target.name), ('version_no', '=', 2)])
        self.assertEqual(len(revision), 1)
        self.assertEqual(revision.target_amount, 45000.0)
        self.assertEqual(revision.state, 'draft', 'the revision waits to be published')
        revision.action_publish()
        self.assertEqual(revision.state, 'published')
        self.assertEqual(target.target_amount, 50000.0)
        with self.assertRaises(IncentiveRefusal):
            target.write({'target_amount': 40000.0})

    def test_revision_without_reason_is_refused(self):
        target = self._store_target()
        target.action_publish()
        for reason in ('', False):
            with self.assertRaises(UserError):
                service('target.publish').revise(target, 45000.0, date(2026, 12, 15), reason)
        self.assertFalse(self.env['incentive.target'].search([('name', '=', target.name), ('version_no', '=', 2)]))

    def test_revision_without_effective_date_is_refused(self):
        target = self._store_target()
        target.action_publish()
        with self.assertRaises(UserError):
            service('target.publish').revise(target, 45000.0, False, 'Store closed for works')


@tagged('post_install', '-at_install')
class TestAssignmentOverlapAcceptance(TargetCommon):
    """Requirements: FR-SAP-0005, FR-SAP-0006. Scenarios: SC-SAP-0005-1, SC-SAP-0006-1."""

    def _anna_dec(self, allocation=100.0):
        first = self._employee_target(self.anna, 'Anna December target', date(2026, 12, 1), date(2026, 12, 31))
        return first, self._assign(first, self.anna, date(2026, 12, 1), date(2026, 12, 31), allocation)

    def _second(self, date_from, date_to, allocation=100.0):
        second = self._employee_target(self.anna, 'Anna second target', date_from, date_to)
        return self._assign(second, self.anna, date_from, date_to, allocation)

    @mute_logger('odoo.sql_db')
    def test_overlap_is_refused_naming_the_existing_assignment(self):
        first, existing = self._anna_dec()
        with self.assertRaises((UserError, ValidationError)) as caught:
            self._second(date(2026, 12, 10), date(2026, 12, 31))
        message = str(caught.exception)
        self.assertTrue(first.name in message or existing.display_name in message,
                        'the refusal names the overlapping assignment: %s' % message)

    def test_overlap_is_accepted_with_a_fifty_fifty_allocation(self):
        self._anna_dec(allocation=50.0)
        second = self._second(date(2026, 12, 10), date(2026, 12, 31), allocation=50.0)
        self.assertTrue(second.exists())

    def test_allocations_not_totalling_one_hundred_are_refused(self):
        self._anna_dec(allocation=60.0)
        with self.assertRaises((UserError, ValidationError)):
            self._second(date(2026, 12, 10), date(2026, 12, 31), allocation=60.0)

    def test_assignment_ending_the_day_before_does_not_overlap(self):
        self._assign(
            self._employee_target(self.anna, 'Anna first week', date(2026, 12, 1), date(2026, 12, 9)),
            self.anna, date(2026, 12, 1), date(2026, 12, 9))
        second = self._second(date(2026, 12, 10), date(2026, 12, 31))
        self.assertTrue(second.exists())

    def test_assignment_ending_on_the_first_day_overlaps(self):
        self._assign(self._employee_target(self.anna, 'Anna first ten days', date(2026, 12, 1), date(2026, 12, 10)),
                     self.anna, date(2026, 12, 1), date(2026, 12, 10))
        with self.assertRaises((UserError, ValidationError)):
            self._second(date(2026, 12, 10), date(2026, 12, 31))

    def test_another_measure_or_another_employee_does_not_overlap(self):
        self._anna_dec()
        other_measure = self._employee_target(self.anna, 'Anna units', date(2026, 12, 1), date(2026, 12, 31),
                                              measure='quantity')
        self.assertTrue(self._assign(other_measure, self.anna, date(2026, 12, 1), date(2026, 12, 31)).exists())
        other_person = self._employee_target(self.ben, 'Ben December', date(2026, 12, 1), date(2026, 12, 31))
        self.assertTrue(self._assign(other_person, self.ben, date(2026, 12, 1), date(2026, 12, 31)).exists())

    def test_mid_month_joiner_target_is_prorated_by_calendar_days(self):
        target = self._employee_target(self.ben, 'Ben joiner', date(2026, 12, 1), date(2026, 12, 31), value=3100.0)
        assignment = self._assign(target, self.ben, date(2026, 12, 17), date(2026, 12, 31))
        self.assertEqual(assignment.prorated_value, 1500.0, '15 of 31 days of 3100.00')

    def test_leaver_target_is_prorated_to_the_last_day(self):
        target = self._employee_target(self.ben, 'Ben leaver', date(2026, 12, 1), date(2026, 12, 31), value=3100.0)
        assignment = self._assign(target, self.ben, date(2026, 12, 1), date(2026, 12, 16))
        self.assertEqual(assignment.prorated_value, 1600.0, '16 of 31 days of 3100.00')

    def test_full_month_assignment_carries_the_full_value(self):
        target = self._employee_target(self.ben, 'Ben full', date(2026, 12, 1), date(2026, 12, 31), value=3100.0)
        assignment = self._assign(target, self.ben, date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(assignment.prorated_value, 3100.0)

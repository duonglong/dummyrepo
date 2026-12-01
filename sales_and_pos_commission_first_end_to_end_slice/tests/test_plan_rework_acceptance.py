"""Acceptance tests of EMPTY-50 (frequencies on plan versions, frozen plan channel/currency/company,
terms-editor approval refusal).

Requirements: FR-SAP-0011 (editors of terms cannot approve), FR-SAP-068, FR-SAP-069
Scenarios: SC-SAP-068-01, SC-SAP-069-01, SC-SAP-0011-1 (author-or-editor parts; the retroactive
adjustment part belongs to the retroactive-correction task EMPTY-48)

Names the design leaves open (decided here, in the module note):
- frequency fields on incentive.plan.version: calculation_frequency, settlement_frequency;
- services/plan/frequency.py settlement_frequency_for(plan, period): ``period`` is a date inside
  the period (the first day of the month is passed);
- a refusal of a frozen plan setting is a UserError whose text says to create a new plan;
- the 'reviewer who added a tier' is a user in the reviewer and the administrator groups, because a
  reviewer alone has read access only; the guard must still count her as an editor.
The plan form's other fields are left to the template: the form step only sets name and template.
"""
import importlib
from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from . import test_plan_acceptance as base

M = 'sales_and_pos_commission_first_end_to_end_slice'


def code_of(exc):
    return getattr(exc, 'code', None)


class ReworkCommon(base.PlanCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.u_dan = cls._user('rw_dan', 'admin')
        cls.u_carla2 = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'rw_carla', 'login': 'rw_carla', 'email': 'rw_carla@example.com',
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('%s.group_incentive_reviewer' % M).id,
                                       env.ref('%s.group_incentive_admin' % M).id])]})

    def _ver(self, number=1, plan=None, author=None, date_start=date(2026, 1, 1), rate=2.0, rules=True, **extra):
        author = author or self.u_bob
        vals = {
            'plan_id': (plan or self.plan).id, 'number': number, 'date_start': date_start,
            'milestone': 'inv_posted', 'basis': 'invoiced', 'recovery_method': 'carry_forward'}
        vals.update(extra)
        version = self.env['incentive.plan.version'].with_user(author).create(vals)
        if rules:
            self.env['incentive.rule'].with_user(author).create({
                'version_id': version.id, 'name': 'Flat', 'priority': 10,
                'rule_type': 'flat', 'amount_mode': 'percent', 'rate_percent': rate})
        return version

    def _new_plan(self, name):
        return self.env['incentive.plan'].with_user(self.u_bob).create({
            'name': name, 'company_id': self.company.id, 'owner_id': self.u_bob.id,
            'channel': 'sale', 'currency_id': self.company.currency_id.id})


@tagged('post_install', '-at_install')
class TestVersionFrequencyAcceptance(ReworkCommon):
    """Requirements: FR-SAP-068. Scenario: SC-SAP-068-01."""

    def test_new_version_copies_frequencies_and_changes_independently(self):
        plan = self._new_plan('Sales Q1')
        v1 = self._ver(plan=plan, calculation_frequency='daily', settlement_frequency='monthly')
        self._approved(v1)
        v2 = v1.with_user(self.u_bob).copy()
        self.assertEqual(v2.calculation_frequency, 'daily')
        self.assertEqual(v2.settlement_frequency, 'monthly')
        v2.with_user(self.u_bob).write({'settlement_frequency': 'quarterly'})
        self.assertEqual(v2.settlement_frequency, 'quarterly')
        self.assertEqual(v1.settlement_frequency, 'monthly')

    def test_frequencies_are_required_on_a_version(self):
        version = self._ver()
        self.assertTrue(version.calculation_frequency)
        self.assertTrue(version.settlement_frequency)
        self.assertTrue(version._fields['calculation_frequency'].required)
        self.assertTrue(version._fields['settlement_frequency'].required)

    def test_plan_no_longer_holds_frequencies(self):
        self.assertNotIn('calculation_frequency', self.env['incentive.plan']._fields)
        self.assertNotIn('settlement_frequency', self.env['incentive.plan']._fields)

    def test_approved_calculation_frequency_change_refused(self):
        version = self._approved(self._ver(calculation_frequency='daily', settlement_frequency='monthly'))
        with self.assertRaises(UserError):
            version.with_user(self.u_dan).write({'calculation_frequency': 'weekly'})
        self.assertEqual(version.calculation_frequency, 'daily')

    def test_approved_settlement_frequency_change_refused(self):
        version = self._approved(self._ver(calculation_frequency='daily', settlement_frequency='monthly'))
        with self.assertRaises(UserError):
            version.with_user(self.u_dan).write({'settlement_frequency': 'quarterly'})
        self.assertEqual(version.settlement_frequency, 'monthly')

    def test_draft_frequency_may_change(self):
        version = self._ver(calculation_frequency='daily', settlement_frequency='monthly')
        version.with_user(self.u_bob).write({'calculation_frequency': 'weekly'})
        self.assertEqual(version.calculation_frequency, 'weekly')

    def test_template_prefills_first_version(self):
        form = Form(self.env['incentive.plan'].with_user(self.u_dan))
        form.name = 'Tills Dec'
        form.template_kind = 'cashier'
        plan = form.save()
        version = plan.version_ids.sorted('number')[:1]
        self.assertTrue(version, 'the template creates the first version')
        self.assertTrue(version.calculation_frequency)
        self.assertTrue(version.settlement_frequency)

    def test_settlement_frequency_for_a_period(self):
        frequency = importlib.import_module('odoo.addons.%s.services.plan.frequency' % M)
        plan = self._new_plan('Rhythm')
        v1 = self._ver(plan=plan, date_start=date(2026, 1, 1),
                       calculation_frequency='daily', settlement_frequency='monthly')
        v2 = self._ver(number=2, plan=plan, date_start=date(2026, 7, 1),
                       calculation_frequency='daily', settlement_frequency='quarterly')
        self._approved(v1)
        self._approved(v2)
        self.assertEqual(frequency.settlement_frequency_for(plan, date(2026, 8, 1)), 'quarterly')
        self.assertEqual(frequency.settlement_frequency_for(plan, date(2026, 5, 1)), 'monthly')


@tagged('post_install', '-at_install')
class TestPlanFrozenSettingsAcceptance(ReworkCommon):
    """Requirements: FR-SAP-069. Scenario: SC-SAP-069-01."""

    def _frozen_plan(self):
        plan = self._new_plan('Sales Q1')
        self._approved(self._ver(plan=plan))
        return plan

    def test_channel_change_after_approval_refused(self):
        plan = self._frozen_plan()
        with self.assertRaises(UserError) as cm:
            plan.with_user(self.u_dan).write({'channel': 'pos'})
        self.assertIn('new plan', str(cm.exception).lower())
        self.assertEqual(plan.channel, 'sale')

    def test_currency_change_after_approval_refused(self):
        usd = self.env.ref('base.USD')
        usd.active = True
        eur = self.env.ref('base.EUR')
        eur.active = True
        plan = self._new_plan('Sales EUR')
        plan.currency_id = eur
        self._approved(self._ver(plan=plan))
        with self.assertRaises(UserError) as cm:
            plan.with_user(self.u_dan).write({'currency_id': usd.id})
        self.assertIn('new plan', str(cm.exception).lower())
        self.assertEqual(plan.currency_id, eur)

    def test_company_change_after_approval_refused(self):
        plan = self._frozen_plan()
        other = self.env['res.company'].create({'name': 'Rework Other Co'})
        self.u_bob.write({'company_ids': [Command.link(other.id)]})
        with self.assertRaises(UserError):
            plan.write({'company_id': other.id})
        self.assertEqual(plan.company_id, self.company)

    def test_template_kind_write_on_frozen_plan_keeps_channel(self):
        plan = self._frozen_plan()
        try:
            with self.cr.savepoint():
                plan.write({'template_kind': 'cashier'})
        except UserError:
            pass  # a refusal is as good as a no-op; the channel must not move either way
        self.assertEqual(plan.channel, 'sale')

    def test_change_allowed_while_only_testing_version(self):
        plan = self._new_plan('Draft plan')
        self._to_testing(self._ver(plan=plan))
        plan.with_user(self.u_dan).write({'channel': 'pos'})
        self.assertEqual(plan.channel, 'pos')

    def test_change_allowed_with_only_draft_version(self):
        plan = self._new_plan('Draft only')
        self._ver(plan=plan)
        plan.with_user(self.u_dan).write({'channel': 'both'})
        self.assertEqual(plan.channel, 'both')


@tagged('post_install', '-at_install')
class TestTermsEditorApprovalAcceptance(ReworkCommon):
    """Requirements: FR-SAP-0011. Scenario: SC-SAP-0011-1 (editor parts)."""

    def test_author_is_an_editor_of_the_version_he_creates(self):
        version = self._ver(number=3)
        self.assertIn(self.u_bob, version.terms_editor_ids)

    def test_admin_who_changed_rate_cannot_approve(self):
        version = self._to_testing(self._ver(number=3))
        version.rule_ids.with_user(self.u_dan).write({'rate_percent': 3.0})
        self.assertIn(self.u_dan, version.terms_editor_ids)
        with self.assertRaises(UserError) as cm:
            version.with_user(self.u_dan).action_approve()
        self.assertEqual(code_of(cm.exception), 'self_approval')
        self.assertEqual(version.state, 'testing')
        self.assertFalse(version.approver_id)

    def test_reviewer_who_added_a_tier_cannot_approve(self):
        version = self._ver(number=3, rules=False)
        rule = self.env['incentive.rule'].with_user(self.u_bob).create({
            'version_id': version.id, 'name': 'Tiered', 'priority': 10,
            'rule_type': 'tiered', 'amount_mode': 'percent'})
        self.env['incentive.rule.tier'].with_user(self.u_carla2).create({
            'rule_id': rule.id, 'from_percent': 80.0, 'rate_percent': 2.0})
        version.with_user(self.u_bob).action_submit_testing()
        with self.assertRaises(UserError) as cm:
            version.with_user(self.u_carla2).action_approve()
        self.assertEqual(code_of(cm.exception), 'self_approval')
        self.assertEqual(version.state, 'testing')

    def test_untouched_reviewer_still_approves(self):
        version = self._to_testing(self._ver(number=3))
        version.rule_ids.with_user(self.u_dan).write({'rate_percent': 3.0})
        version.with_user(self.u_carla).action_approve()
        self.assertEqual(version.state, 'approved')
        self.assertEqual(version.approver_id, self.u_carla)

    def test_moving_state_is_not_a_change_of_terms(self):
        version = self._ver(number=3)
        version.with_user(self.u_dan).action_submit_testing()
        self.assertNotIn(self.u_dan, version.terms_editor_ids)
        version.with_user(self.u_dan).action_approve()
        self.assertEqual(version.state, 'approved')
        self.assertEqual(version.approver_id, self.u_dan)

    def test_new_version_starts_with_only_its_author(self):
        v3 = self._to_testing(self._ver(number=3))
        v3.rule_ids.with_user(self.u_dan).write({'rate_percent': 3.0})
        v3.with_user(self.u_carla).action_approve()
        v4 = v3.with_user(self.u_bob).copy()
        self.assertEqual(v4.terms_editor_ids, self.u_bob)
        v4.with_user(self.u_bob).action_submit_testing()
        v4.with_user(self.u_dan).action_approve()
        self.assertEqual(v4.state, 'approved')
        self.assertEqual(v4.approver_id, self.u_dan)

    def test_version_term_write_records_the_editor(self):
        version = self._ver(number=3)
        version.with_user(self.u_dan).write({'threshold_percent': 10.0})
        self.assertIn(self.u_dan, version.terms_editor_ids)

    def test_rule_create_and_unlink_record_the_editor(self):
        version = self._ver(number=3)
        rule = self.env['incentive.rule'].with_user(self.u_dan).create({
            'version_id': version.id, 'name': 'Extra', 'priority': 20,
            'rule_type': 'flat', 'amount_mode': 'percent', 'rate_percent': 1.0})
        self.assertIn(self.u_dan, version.terms_editor_ids)
        other = self._ver(number=4)
        other_rule = other.rule_ids
        other_rule.with_user(self.u_adm2).unlink()
        self.assertIn(self.u_adm2, other.terms_editor_ids)
        self.assertTrue(rule.exists())

    def test_tier_write_and_unlink_record_the_editor(self):
        version = self._ver(number=3, rules=False)
        rule = self.env['incentive.rule'].with_user(self.u_bob).create({
            'version_id': version.id, 'name': 'Tiered', 'priority': 10,
            'rule_type': 'tiered', 'amount_mode': 'percent'})
        tier = self.env['incentive.rule.tier'].with_user(self.u_bob).create({
            'rule_id': rule.id, 'from_percent': 0.0, 'rate_percent': 1.0})
        tier.with_user(self.u_dan).write({'rate_percent': 2.0})
        self.assertIn(self.u_dan, version.terms_editor_ids)
        tier.with_user(self.u_adm2).unlink()
        self.assertIn(self.u_adm2, version.terms_editor_ids)

    def test_condition_and_precedence_lines_record_the_editor(self):
        version = self._ver(number=3)
        self.env['incentive.rule.condition'].with_user(self.u_dan).create({
            'rule_id': version.rule_ids.id, 'node_type': 'leaf', 'dimension': 'net_sales',
            'operator': 'gte', 'value_number': 100.0})
        self.assertIn(self.u_dan, version.terms_editor_ids)
        self.env['incentive.plan.precedence'].with_user(self.u_adm2).create({
            'version_id': version.id, 'sequence': 10, 'source': 'salesperson'})
        self.assertIn(self.u_adm2, version.terms_editor_ids)

    def test_superuser_writes_are_not_recorded(self):
        version = self._ver(number=3)
        before = version.terms_editor_ids
        version.rule_ids.write({'rate_percent': 5.0})  # superuser environment of the test
        version.write({'threshold_percent': 5.0})
        self.assertEqual(version.terms_editor_ids, before)

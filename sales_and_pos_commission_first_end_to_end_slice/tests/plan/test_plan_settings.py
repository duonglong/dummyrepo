"""Plan settings: templates, counting milestone, single company.

Requirements: FR-SAP-0009, BR-SAP-0007
"""
from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from ..test_plan_acceptance import M, PlanCommon, code_of

TEMPLATES = {
    'cashier': ('pos', 'pos_paid', ['cashier', 'store_default']),
    'store_staff': ('pos', 'pos_paid', ['cashier', 'store_default']),
    'sales_rep': ('sale', 'inv_posted', ['explicit', 'salesperson']),
    'account_manager': ('sale', 'so_confirmed', ['explicit', 'salesperson']),
    'team_leader': ('both', 'inv_posted', ['salesperson', 'cashier']),
    'store_manager': ('pos', 'pos_paid', ['store_default']),
}


@tagged('post_install', '-at_install')
class TestPlanSettings(PlanCommon):
    """Requirements: FR-SAP-0009."""

    def _form_plan(self, user, company, name, kind):
        # Form sets the fields and saves; the template fills the rest
        env = self.env['incentive.plan'].with_user(user).with_company(company)
        form = Form(env)
        form.name = name
        form.template_kind = kind
        return form.save()

    def test_sales_rep_template_through_the_form_uses_the_company_currency(self):
        """SC-SAP-0009-1: the plan form fills channel, currency, milestone and credit order from the template."""
        eur = self.env.ref('base.EUR')
        eur.active = True
        company = self.env['res.company'].create({'name': 'EUR Plan Co', 'currency_id': eur.id})
        self.u_adm2.write({'company_ids': [Command.link(company.id)]})
        plan = self._form_plan(self.u_adm2, company, 'Sales Q1', 'sales_rep')
        self.assertEqual((plan.channel, plan.currency_id, plan.company_id), ('sale', eur, company))
        version = plan.version_ids
        self.assertEqual((len(version), version.number, version.state), (1, 1, 'draft'))
        self.assertEqual(version.milestone, 'inv_posted')
        self.assertEqual(version.precedence_ids.sorted('sequence').mapped('source'), ['explicit', 'salesperson'])
        self.assertEqual(version.date_start, date.today())

    def test_every_template_creates_its_first_version(self):
        for kind, (channel, milestone, steps) in TEMPLATES.items():
            plan = self.env['incentive.plan'].with_user(self.u_bob).create({
                'name': kind, 'template_kind': kind, 'company_id': self.company.id, 'owner_id': self.u_bob.id})
            self.assertEqual(plan.channel, channel, kind)
            self.assertEqual(plan.version_ids.milestone, milestone, kind)
            self.assertEqual(plan.version_ids.precedence_ids.sorted('sequence').mapped('source'), steps, kind)

    def test_templates_are_not_listed_as_plans(self):
        plans = self.env['incentive.plan'].with_user(self.u_bob).search([])
        self.assertFalse(plans.filtered('is_template'))

    def test_custom_plan_starts_without_a_version(self):
        self.assertFalse(self.plan.version_ids)
        self.assertEqual(self.plan.rule_count, 0)

    def test_version_numbers_follow_each_other(self):
        first = self.env['incentive.plan.version'].with_user(self.u_bob).create({
            'plan_id': self.plan.id, 'date_start': date(2026, 1, 1), 'milestone': 'inv_posted',
            'basis': 'invoiced', 'recovery_method': 'carry_forward'})
        second = first.copy()
        self.assertEqual((first.number, second.number), (1, 2))
        self.assertEqual(second.previous_version_id, first)

    def test_missing_milestone_refused_with_a_message(self):
        version = self._version()
        with self.assertRaises(ValidationError) as caught:
            version.write({'milestone': False})
        self.assertIn('counting milestone', str(caught.exception))

    def test_owner_must_work_in_the_plan_company(self):
        other = self.env['res.company'].create({'name': 'Other Plan Co'})
        with self.assertRaises(ValidationError):
            self.env['incentive.plan'].with_user(self.u_bob).create({
                'name': 'Foreign', 'company_id': other.id, 'owner_id': self.u_bob.id,
                'channel': 'sale', 'currency_id': other.currency_id.id})

    def test_split_cap_and_dates_validated(self):
        version = self._version()
        for vals in ({'split_cap_percent': 0.0}, {'split_cap_percent': 100.01},
                     {'date_end': date(2025, 12, 31)}):
            with self.assertRaises(ValidationError, msg=str(vals)):
                version.write(vals)
        version.write({'split_cap_percent': 100.0})

    def test_plan_terms_frozen_once_a_version_is_approved(self):
        self._approved(self._version())
        for vals in ({'channel': 'pos'}, {'currency_id': self.env.ref('base.EUR').id}):
            with self.assertRaises(UserError, msg=str(vals)) as caught:
                self.plan.with_user(self.u_bob).write(vals)
            self.assertEqual(code_of(caught.exception), 'version_immutable')
        self.plan.with_user(self.u_bob).write({'name': 'Renamed'})
        self.assertEqual(self.plan.name, 'Renamed')

    def test_changing_template_on_frozen_plan_cannot_recompute_channel(self):
        """Q1: template_kind recomputes the stored channel past a guard that reads only the written keys."""
        self.plan.with_user(self.u_bob).write({'template_kind': 'custom', 'channel': 'both'})
        self._approved(self._version())
        with self.assertRaises(UserError) as caught:
            self.plan.with_user(self.u_bob).write({'template_kind': 'cashier'})
        self.assertEqual(code_of(caught.exception), 'version_immutable')
        self.assertEqual(self.plan.channel, 'both')

    def test_plan_with_approved_version_cannot_be_deleted_but_draft_plan_can(self):
        approved_plan = self.env['incentive.plan'].with_user(self.u_bob).create({
            'name': 'P2', 'company_id': self.company.id, 'owner_id': self.u_bob.id})
        self._approved(self._version(plan=approved_plan))
        with self.assertRaises(UserError):
            approved_plan.with_user(self.u_bob).unlink()
        draft_plan = self.env['incentive.plan'].with_user(self.u_bob).create({
            'name': 'P3', 'company_id': self.company.id, 'owner_id': self.u_bob.id})
        self._version(plan=draft_plan)
        draft_plan.with_user(self.u_bob).unlink()
        self.assertFalse(draft_plan.exists())

    def test_plan_form_shows_no_rules_for_a_new_plan(self):
        """UX-SAP-001 empty state: the Rules tab hint reads rule_count; a plan without rules has none."""
        form = Form(self.env['incentive.plan'].with_user(self.u_bob))
        form.name = 'Empty'
        self.assertEqual(form.rule_count, 0)
        self.assertEqual(form.save().rule_count, 0)
        self._version(plan=self.plan)
        self.assertEqual(self.plan.rule_count, 1)

    def test_frozen_plan_refusal_points_to_a_new_plan(self):
        """Requirements: FR-SAP-069."""
        self._approved(self._version())
        with self.assertRaises(UserError) as caught:
            self.plan.with_user(self.u_bob).write({'channel': 'pos'})
        self.assertIn('new plan', str(caught.exception))
        self.assertEqual(self.plan.channel, 'sale')

    def test_plan_flags_an_approved_version_for_the_form(self):
        """Requirements: FR-SAP-069. The form reads channel, currency and company only once a version is approved."""
        self.assertFalse(self.plan.has_approved_version)
        self._approved(self._version())
        self.assertTrue(self.plan.has_approved_version)

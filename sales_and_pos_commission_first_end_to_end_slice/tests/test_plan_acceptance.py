"""Acceptance tests of EMPTY-26 (plans, versions, rules, lifecycle, second-person approval).

Requirements: FR-SAP-0009, FR-SAP-0010, FR-SAP-0011 (author refused, retroactive flag),
FR-SAP-0016 (save refusal of deep rules), FR-SAP-0066, BR-SAP-0007
Scenarios: SC-SAP-0009-1, SC-SAP-0010-1, SC-SAP-0011-1 (author part), SC-SAP-0016-1 (save part),
SC-SAP-0066-1

Method names the design leaves open (decided here, in the module note): on
incentive.plan.version: action_submit_testing (draft -> testing), action_approve,
action_schedule, action_suspend; copy() yields the new draft version ('New version');
_cron_activate() reads today's date from the clock (tests freeze it).
The plan form is driven with Form: set name and template, save; the form's
other fields are left to the template.
"""
from datetime import date

from freezegun import freeze_time
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

M = 'sales_and_pos_commission_first_end_to_end_slice'


def code_of(exc):
    return getattr(exc, 'code', None)


class PlanCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FR-SAP-0017: a flat percentage rule with no cap is refused at approval on a plan with no
        # budget. Every version of these fixtures (also those of the classes that extend this one)
        # therefore gets a plan budget by default, so approving a plain 2% rule stays approvable.
        cls.env = cls.env(context=dict(cls.env.context, default_budget_amount=1000000.0))
        env = cls.env
        cls.company = env.company
        cls.u_bob = cls._user('pl_bob', 'admin')
        cls.u_adm2 = cls._user('pl_adm2', 'admin')
        cls.u_carla = cls._user('pl_carla', 'reviewer')
        cls.u_cash = cls._user('pl_cash', 'cashier')
        cls.u_sys = env['res.users'].with_context(no_reset_password=True).create({
            'name': 'pl_sys', 'login': 'pl_sys', 'email': 'pl_sys@example.com',
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('base.group_system').id])]})
        cls.plan = env['incentive.plan'].with_user(cls.u_bob).create({
            'name': 'Plan A', 'company_id': cls.company.id, 'owner_id': cls.u_bob.id,
            'channel': 'sale', 'currency_id': cls.company.currency_id.id})

    @classmethod
    def _user(cls, login, group):
        env = cls.env
        return env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('%s.group_incentive_%s' % (M, group)).id])]})

    def _version(self, number=1, author=None, plan=None, date_start=date(2026, 1, 1),
                 date_end=False, rate=2.0, rules=True):
        author = author or self.u_bob
        version = self.env['incentive.plan.version'].with_user(author).create({
            'plan_id': (plan or self.plan).id, 'number': number,
            'date_start': date_start, 'date_end': date_end,
            'milestone': 'inv_posted', 'basis': 'invoiced', 'budget_amount': 1000000.0,
            'recovery_method': 'carry_forward'})
        if rules:
            self.env['incentive.rule'].with_user(author).create({
                'version_id': version.id, 'name': 'Flat', 'priority': 10,
                'rule_type': 'flat', 'amount_mode': 'percent', 'rate_percent': rate})
        return version

    def _to_testing(self, version):
        version.with_user(version.create_uid).action_submit_testing()
        return version

    def _approved(self, version, approver=None):
        self._to_testing(version)
        version.with_user(approver or self.u_carla).action_approve()
        return version

    def _active(self, version, today):
        self._approved(version)
        with freeze_time(today):
            version.with_user(self.u_adm2).action_schedule()
            version.with_user(self.u_adm2)._cron_activate()
        return version


@tagged('post_install', '-at_install')
class TestPlanSettingsAcceptance(PlanCommon):
    """Requirements: FR-SAP-0009. Scenario: SC-SAP-0009-1."""

    def test_sales_rep_plan_from_template(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        company = self.env['res.company'].create({'name': 'EUR Plan Co', 'currency_id': eur.id})
        self.u_adm2.write({'company_ids': [Command.link(company.id)]})
        # with_company exists on recordsets, not on Environment
        form = Form(self.env['incentive.plan'].with_user(self.u_adm2).with_company(company))
        form.name = 'Sales Q1'
        form.template_kind = 'sales_rep'
        plan = form.save()
        self.assertEqual(plan.channel, 'sale')
        self.assertEqual(plan.currency_id, eur)
        version = plan.version_ids.sorted('number')[:1]
        self.assertTrue(version, 'the template creates the first draft version')
        self.assertEqual(version.milestone, 'inv_posted')
        steps = version.precedence_ids.sorted('sequence').mapped('source')
        self.assertEqual(steps, ['explicit', 'salesperson'])

    def test_clearing_the_milestone_is_refused(self):
        version = self._version()
        with mute_logger('odoo.sql_db'), self.assertRaises((ValidationError, IntegrityError)):
            version.write({'milestone': False})
            self.env.flush_all()
        self.assertEqual(version.milestone, 'inv_posted')

    def test_version_without_milestone_cannot_be_created(self):
        with mute_logger('odoo.sql_db'), self.assertRaises((ValidationError, IntegrityError)):
            self.env['incentive.plan.version'].create({
                'plan_id': self.plan.id, 'number': 9, 'date_start': date(2026, 1, 1),
                'basis': 'invoiced', 'recovery_method': 'carry_forward'})
            self.env.flush_all()


@tagged('post_install', '-at_install')
class TestVersionLifecycleAcceptance(PlanCommon):
    """Requirements: FR-SAP-0010, BR-SAP-0007. Scenario: SC-SAP-0010-1."""

    def test_allowed_chain_draft_to_active(self):
        version = self._version()
        self.assertEqual(version.state, 'draft')
        version.with_user(self.u_bob).action_submit_testing()
        self.assertEqual(version.state, 'testing')
        version.with_user(self.u_carla).action_approve()
        self.assertEqual(version.state, 'approved')
        with freeze_time('2025-12-01'):
            version.with_user(self.u_adm2).action_schedule()
            self.assertEqual(version.state, 'scheduled')
        with freeze_time('2026-01-01'):
            version.with_user(self.u_adm2)._cron_activate()
        self.assertEqual(version.state, 'active')

    def test_draft_cannot_jump_to_active_or_approved(self):
        version = self._version()
        for target in ('active', 'approved', 'scheduled'):
            with self.assertRaises(UserError, msg=target):
                version.write({'state': target})
        self.assertEqual(version.state, 'draft')

    def test_edit_of_approved_version_refused_and_new_draft_offered(self):
        version = self._approved(self._version(number=2, rate=2.0))
        rule = version.rule_ids
        with self.assertRaises(UserError) as cm:
            rule.with_user(self.u_adm2).write({'rate_percent': 3.0})
        self.assertIn(code_of(cm.exception), ('version_immutable', 'immutable'))
        self.assertEqual(rule.rate_percent, 2.0)
        new = version.copy()
        self.assertEqual(new.state, 'draft')
        self.assertEqual(new.plan_id, version.plan_id)
        self.assertNotEqual(new.number, version.number)

    def test_terms_of_approved_version_refused_at_write_level(self):
        version = self._approved(self._version())
        with self.assertRaises(UserError):
            version.with_user(self.u_adm2).write({'milestone': 'so_confirmed'})
        with self.assertRaises(UserError):
            self.env['incentive.rule'].with_user(self.u_adm2).create({
                'version_id': version.id, 'name': 'Late', 'priority': 20,
                'rule_type': 'flat', 'amount_mode': 'percent', 'rate_percent': 1.0})
        with self.assertRaises(UserError):
            version.rule_ids.with_user(self.u_adm2).unlink()
        self.assertEqual(version.milestone, 'inv_posted')
        self.assertEqual(len(version.rule_ids), 1)

    def test_draft_terms_may_change(self):
        version = self._version()
        version.rule_ids.with_user(self.u_bob).write({'rate_percent': 3.0})
        self.assertEqual(version.rule_ids.rate_percent, 3.0)

    def test_scheduled_becomes_active_and_previous_expires(self):
        v1 = self._active(self._version(number=1, date_start=date(2026, 1, 1)),
                          '2026-06-01')
        self.assertEqual(v1.state, 'active')
        v2 = self._approved(self._version(number=2, date_start=date(2027, 1, 1)))
        with freeze_time('2026-12-01'):
            v2.with_user(self.u_adm2).action_schedule()
        with freeze_time('2026-12-31'):
            v2._cron_activate()
        self.assertEqual((v1.state, v2.state), ('active', 'scheduled'))
        with freeze_time('2027-01-01'):
            v2._cron_activate()
        self.env.flush_all()
        self.assertEqual((v1.state, v2.state), ('expired', 'active'))
        self.assertEqual(self.plan.active_version_id, v2)

    def test_active_version_expires_after_its_end_date(self):
        v1 = self._active(self._version(number=1, date_end=date(2026, 12, 31)), '2026-06-01')
        with freeze_time('2026-12-31'):
            v1._cron_activate()
        self.assertEqual(v1.state, 'active')
        with freeze_time('2027-01-01'):
            v1._cron_activate()
        self.assertEqual(v1.state, 'expired')

    def test_start_before_today_on_active_plan_is_retroactive(self):
        self._active(self._version(number=1, date_start=date(2026, 1, 1)), '2026-06-01')
        retro = self._version(number=2, date_start=date(2026, 6, 1))
        same_day = self._version(number=3, date_start=date(2026, 6, 15))
        with freeze_time('2026-06-15'):
            self._approved(retro)
            self._approved(same_day)
            self.env.flush_all()
        self.assertTrue(retro.is_retroactive)
        self.assertFalse(same_day.is_retroactive)


@tagged('post_install', '-at_install')
class TestApprovalAndAuditAcceptance(PlanCommon):
    """Requirements: FR-SAP-0011, FR-SAP-0065, FR-SAP-0066. Scenarios: SC-SAP-0011-1 (author part),
    SC-SAP-0066-1."""

    def test_author_cannot_approve_own_version(self):
        version = self._to_testing(self._version(number=3, author=self.u_bob))
        with self.assertRaises(UserError) as cm:
            version.with_user(self.u_bob).action_approve()
        self.assertEqual(code_of(cm.exception), 'self_approval')
        self.assertEqual(version.state, 'testing')
        self.assertFalse(version.approver_id)
        self.env.flush_all()
        self.assertFalse(self.env['incentive.audit.event'].search_count([
            ('res_model', '=', 'incentive.plan.version'), ('res_id', '=', version.id),
            ('action', '=', 'plan_version_approved')]))

    def test_reviewer_approves_and_audit_event_is_written(self):
        version = self._to_testing(self._version(number=3, author=self.u_bob))
        version.with_user(self.u_carla).action_approve()
        self.env.flush_all()
        self.assertEqual(version.state, 'approved')
        self.assertEqual(version.approver_id, self.u_carla)
        self.assertTrue(version.approved_at)
        events = self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.plan.version'), ('res_id', '=', version.id),
            ('action', '=', 'plan_version_approved')])
        self.assertEqual(len(events), 1)
        self.assertEqual(events.user_id, self.u_carla)
        self.assertTrue(events.event_at)
        self.assertIn('testing', str(events.old_values))
        self.assertIn('approved', str(events.new_values))
        with self.assertRaises(UserError):
            events.with_user(self.u_adm2).unlink()
        with self.assertRaises(UserError):
            events.unlink()
        self.assertTrue(events.exists())

    def test_another_admin_may_approve(self):
        version = self._to_testing(self._version(number=4, author=self.u_bob))
        version.with_user(self.u_adm2).action_approve()
        self.assertEqual(version.state, 'approved')

    def test_system_administrator_alone_cannot_approve(self):
        version = self._to_testing(self._version(number=5, author=self.u_bob))
        with self.assertRaises(UserError) as cm:
            version.with_user(self.u_sys).action_approve()
        self.assertIn(code_of(cm.exception), ('no_right', 'not_approver'))
        self.assertEqual(version.state, 'testing')

    def test_cashier_cannot_approve(self):
        version = self._to_testing(self._version(number=6, author=self.u_bob))
        with self.assertRaises(UserError):
            version.with_user(self.u_cash).action_approve()
        self.assertEqual(version.state, 'testing')


@tagged('post_install', '-at_install')
class TestRuleConditionsAcceptance(PlanCommon):
    """Requirements: FR-SAP-0016. Scenario: SC-SAP-0016-1 (too deep refused naming the limit of 3)."""

    def _node(self, rule, parent=None, node_type='leaf'):
        vals = {'rule_id': rule.id, 'node_type': node_type}
        if node_type == 'group':
            vals['logic'] = 'all'
        else:
            vals.update({'dimension': 'channel', 'operator': 'eq', 'value_key': 'pos'})
        if parent:
            vals['parent_id'] = parent.id
        return self.env['incentive.rule.condition'].with_user(self.u_bob).create(vals)

    def _chain(self, rule, groups):
        parent = None
        for _ in range(groups):
            parent = self._node(rule, parent, 'group')
        return self._node(rule, parent)

    def test_depth_three_accepted(self):
        rule = self._version().rule_ids
        leaf = self._chain(rule, 2)
        self.assertEqual(leaf.depth, 3)

    def test_depth_four_refused_naming_the_limit(self):
        rule = self._version().rule_ids
        with self.assertRaises(ValidationError) as cm:
            self._chain(rule, 3)
            self.env.flush_all()
        self.assertIn('3', str(cm.exception))

    def test_few_conditions_accepted_too_many_refused(self):
        rule = self._version().rule_ids
        root = self._node(rule, None, 'group')
        for _ in range(29):
            self._node(rule, root)
        with self.assertRaises(ValidationError):
            for _ in range(2):
                self._node(rule, root)
            self.env.flush_all()


@tagged('post_install', '-at_install')
class TestPlanAccessAcceptance(PlanCommon):
    """Requirements: FR-SAP-0063, FR-SAP-0009 (access per role on plan models)."""

    def test_admin_creates_reviewer_reads(self):
        version = self._version()
        self.assertTrue(version.exists())
        self.assertEqual(version.with_user(self.u_carla).read(['state'])[0]['state'], 'draft')
        self.assertEqual(self.plan.with_user(self.u_carla).read(['name'])[0]['name'], 'Plan A')

    def test_cashier_cannot_read_plan_versions_or_rules(self):
        version = self._version()
        with self.assertRaises(AccessError):
            version.with_user(self.u_cash).read(['state'])
        with self.assertRaises(AccessError):
            version.rule_ids.with_user(self.u_cash).read(['name'])
        with self.assertRaises(AccessError):
            self.env['incentive.plan.version'].with_user(self.u_cash).search([])

    def test_cashier_cannot_create_a_plan(self):
        with self.assertRaises(AccessError):
            self.env['incentive.plan'].with_user(self.u_cash).create({
                'name': 'X', 'company_id': self.company.id, 'owner_id': self.u_cash.id,
                'channel': 'sale', 'currency_id': self.company.currency_id.id})

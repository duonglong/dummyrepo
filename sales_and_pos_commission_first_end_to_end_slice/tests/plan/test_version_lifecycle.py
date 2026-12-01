"""Version lifecycle, immutability and approval audit.

Requirements: FR-SAP-0010, FR-SAP-0011, FR-SAP-0066, BR-SAP-0007
"""
from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..test_plan_acceptance import PlanCommon, code_of


@tagged('post_install', '-at_install')
class TestVersionLifecycle(PlanCommon):
    """Requirements: FR-SAP-0010, BR-SAP-0007."""

    def _events(self, version, action):
        self.env.flush_all()
        return self.env['incentive.audit.event'].search([
            ('res_model', '=', 'incentive.plan.version'), ('res_id', '=', version.id), ('action', '=', action)])

    def test_transitions_outside_the_chain_are_refused(self):
        version = self._to_testing(self._version())
        for method in ('action_schedule', 'action_suspend', 'action_resume', 'action_archive_version'):
            with self.assertRaises(UserError, msg=method) as caught:
                getattr(version.with_user(self.u_adm2), method)()
            self.assertEqual(code_of(caught.exception), 'invalid_transition')
        self.assertEqual(version.state, 'testing')

    def test_state_and_approval_cannot_be_written_directly(self):
        version = self._to_testing(self._version())
        for vals in ({'state': 'approved'}, {'approver_id': self.u_carla.id}, {'is_retroactive': True}):
            with self.assertRaises(UserError, msg=str(vals)) as caught:
                version.with_user(self.u_adm2).write(vals)
            self.assertEqual(code_of(caught.exception), 'invalid_transition')

    def test_version_cannot_be_created_approved(self):
        with self.assertRaises(UserError):
            self.env['incentive.plan.version'].with_user(self.u_bob).create({
                'plan_id': self.plan.id, 'number': 7, 'date_start': date(2026, 1, 1), 'milestone': 'inv_posted',
                'basis': 'invoiced', 'recovery_method': 'carry_forward', 'approver_id': self.u_carla.id})

    def test_testing_can_return_to_draft_and_draft_terms_stay_editable(self):
        version = self._to_testing(self._version())
        version.with_user(self.u_bob).write({'milestone': 'so_confirmed'})
        version.with_user(self.u_bob).action_return_to_draft()
        self.assertEqual(version.state, 'draft')

    def test_suspend_resume_and_archive(self):
        version = self._active(self._version(), '2026-06-01')
        version.with_user(self.u_adm2).action_suspend()
        self.assertEqual(version.state, 'suspended')
        version.with_user(self.u_adm2).action_resume()
        self.assertEqual(version.state, 'active')
        version.with_user(self.u_adm2).action_suspend()
        with self.assertRaises(UserError):
            version.with_user(self.u_adm2).action_archive_version()

    def test_every_transition_writes_an_audit_event_of_the_caller(self):
        version = self._version()
        version.with_user(self.u_bob).action_submit_testing()
        events = self._events(version, 'plan_changed')
        self.assertEqual(len(events), 1)
        self.assertEqual((events.user_id, events.old_values, events.new_values),
                         (self.u_bob, {'state': 'draft'}, {'state': 'testing'}))

    def test_approved_terms_refuse_tiers_conditions_and_credit_order(self):
        version = self._version()
        rule = version.rule_ids
        rule.write({'rule_type': 'tiered'})
        tier = self.env['incentive.rule.tier'].create({'rule_id': rule.id, 'from_percent': 0, 'rate_percent': 1})
        node = self.env['incentive.rule.condition'].create({
            'rule_id': rule.id, 'node_type': 'leaf', 'dimension': 'channel', 'operator': 'eq', 'value_key': 'pos'})
        step = self.env['incentive.plan.precedence'].create({'version_id': version.id, 'source': 'salesperson'})
        self._approved(version)
        admin = self.u_adm2
        for record, vals in ((tier, {'rate_percent': 3}), (node, {'value_key': 'sale'}),
                             (step, {'source': 'cashier'}), (rule, {'name': 'Renamed'})):
            with self.assertRaises(UserError, msg=record._name) as caught:
                record.with_user(admin).write(vals)
            self.assertEqual(code_of(caught.exception), 'version_immutable')
            with self.assertRaises(UserError, msg=record._name):
                record.with_user(admin).unlink()
        with self.assertRaises(UserError):
            self.env['incentive.rule.tier'].with_user(admin).create({'rule_id': rule.id, 'from_percent': 50, 'rate_percent': 2})
        with self.assertRaises(UserError):
            self.env['incentive.plan.precedence'].with_user(admin).create({'version_id': version.id, 'source': 'cashier'})
        with self.assertRaises(UserError):
            version.with_user(admin).write({'rule_ids': [Command.clear()]})
        with self.assertRaises(UserError):
            version.with_user(admin).unlink()

    def test_rule_cannot_move_into_an_approved_version(self):
        approved = self._approved(self._version(number=1))
        draft = self._version(number=2)
        with self.assertRaises(UserError):
            draft.rule_ids.with_user(self.u_bob).write({'version_id': approved.id})

    def test_new_version_copies_rules_tiers_conditions_and_credit_order(self):
        version = self._version()
        rule = version.rule_ids
        rule.write({'rule_type': 'tiered'})
        self.env['incentive.rule.tier'].create({'rule_id': rule.id, 'from_percent': 0, 'rate_percent': 1})
        group = self.env['incentive.rule.condition'].create({'rule_id': rule.id, 'node_type': 'group', 'logic': 'any'})
        self.env['incentive.rule.condition'].create({
            'rule_id': rule.id, 'parent_id': group.id, 'node_type': 'leaf', 'dimension': 'channel',
            'operator': 'eq', 'value_key': 'pos'})
        self.env['incentive.plan.precedence'].create({'version_id': version.id, 'source': 'salesperson'})
        self._approved(version)
        action = version.with_user(self.u_adm2).action_new_version()
        new = self.env['incentive.plan.version'].browse(action['res_id'])
        self.assertEqual((new.state, new.author_id, new.approver_id), ('draft', self.u_adm2, self.env['res.users']))
        self.assertEqual(new.previous_version_id, version)
        copied_rule = new.rule_ids
        self.assertEqual((copied_rule.name, len(copied_rule.tier_ids)), (rule.name, 1))
        self.assertEqual(new.precedence_ids.mapped('source'), ['salesperson'])
        nodes = copied_rule.condition_ids
        self.assertEqual(len(nodes), 2)
        leaf = nodes.filtered(lambda n: n.node_type == 'leaf')
        self.assertEqual(leaf.parent_id, nodes.filtered(lambda n: n.node_type == 'group'))
        self.assertNotIn(leaf.parent_id, rule.condition_ids)
        new.rule_ids.write({'name': 'Editable now'})

    def test_draft_version_can_be_deleted_approved_not(self):
        draft = self._version(number=1)
        approved = self._approved(self._version(number=2))
        with self.assertRaises(UserError) as caught:
            approved.with_user(self.u_adm2).unlink()
        self.assertEqual(code_of(caught.exception), 'version_immutable')
        draft.with_user(self.u_bob).unlink()
        self.assertFalse(draft.exists())

    def test_end_date_boundary_expires_the_day_after(self):
        version = self._active(self._version(date_end=date(2026, 12, 31)), '2026-06-01')
        with freeze_time('2026-12-31'):
            version._cron_activate()
        self.assertEqual(version.state, 'active')

    def test_retroactive_approval_is_flagged_only_on_a_live_plan(self):
        before_live = self._approved(self._version(number=1, date_start=date(2020, 1, 1)))
        self.assertFalse(before_live.is_retroactive)

    def test_approval_audit_records_the_approver_not_the_author(self):
        version = self._to_testing(self._version(author=self.u_bob))
        version.with_user(self.u_adm2).action_approve()
        event = self._events(version, 'plan_version_approved')
        self.assertEqual((event.user_id, version.approver_id), (self.u_adm2, self.u_adm2))

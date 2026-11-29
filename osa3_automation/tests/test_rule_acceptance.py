"""Acceptance tests of T-002 (automation rule model, access, audit, go-live).

Requirements: BR-OA2-0001, FR-OA2-0001, FR-OA2-0002, FR-OA2-0016, FR-OA2-0021,
NFR-OA2-0005. Scenarios: SC-OA2-0001-1, SC-OA2-0002-1, SC-OA2-0016-1, SC-OA2-0021-1.

The hub's store and user links are discovered through the registry so a test
fails at run time, not at import. The Form helper is not used: the design names
no dialog for these steps, the rule form is plain fields, and Go live is tested
as a method (the button wiring is left to the build, UX-OA2-001).
"""
from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Datetime
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

HUB = 'omnichannel_sales_and_pos_management_hub_3'
REFUSALS = (ValidationError, UserError, IntegrityError, ValueError, AccessError)


@tagged('post_install', '-at_install')
class TestRuleAcceptance(TransactionCase):
    """Requirements: FR-OA2-0001, FR-OA2-0002, FR-OA2-0016, FR-OA2-0021."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.company = cls.env['res.company'].create({'name': 'Retail Co'})
        Store = cls.env['osa3.store']
        cls.downtown = Store.create({'name': 'Downtown', 'company_id': cls.company.id})
        cls.mall = Store.create({'name': 'Mall', 'company_id': cls.company.id})
        base_group = cls.env.ref('base.group_user')

        def make_user(name, group):
            return Users.create({
                'name': name,
                'login': name.lower(),
                'company_id': cls.company.id,
                'company_ids': [(6, 0, cls.company.ids)],
                'group_ids': [(6, 0, [base_group.id, cls.env.ref(f'{HUB}.{group}').id])],
            })

        cls.rae = make_user('Rae', 'group_osa3_manager')
        cls.bob = make_user('Bob', 'group_osa3_supervisor')
        cls._assign_store(cls.bob, cls.downtown)

    @classmethod
    def _assign_store(cls, user, store):
        """Make `user` a member of `store` through whichever hub field links them."""
        for name, field in store._fields.items():
            if field.type == 'many2many' and field.comodel_name == 'res.users':
                store.write({name: [(4, user.id)]})
                return
        for name, field in user._fields.items():
            if field.type == 'many2many' and field.comodel_name == 'osa3.store':
                user.write({name: [(4, store.id)]})
                return
        raise AssertionError('no link between osa3.store and res.users found')

    def _vals(self, **extra):
        vals = {
            'name': 'Stale quotes',
            'company_id': self.company.id,
            'trigger': 'stale_quotation',
            'days': 7,
            'store_ids': [(6, 0, self.downtown.ids)],
            'action_activity': True,
            'severity': 'medium',
            'deadline_hours': 24,
        }
        vals.update(extra)
        return vals

    def _rule(self, user=None, **extra):
        Rule = self.env['osa3.automation.rule'].with_user(user or self.rae)
        return Rule.with_company(self.company).create(self._vals(**extra))

    def _refused(self, func):
        with self.assertRaises(REFUSALS), mute_logger('odoo.sql_db', 'odoo.models'):
            with self.env.cr.savepoint():
                func()

    def _last_audit_id(self):
        self.env.flush_all()
        return self.env['base.audit.log'].sudo().search([], order='id desc', limit=1).id or 0

    # -- SC-OA2-0001-1 ---------------------------------------------------
    def test_save_rule_listed_in_test_mode(self):
        """Requirements: FR-OA2-0001. SC-OA2-0001-1 Save a rule: listed, test mode."""
        rule = self._rule()
        listed = self.env['osa3.automation.rule'].with_user(self.rae).search([('id', '=', rule.id)])
        self.assertEqual(listed, rule)
        self.assertTrue(listed.test_mode)
        self.assertEqual(listed.trigger, 'stale_quotation')
        self.assertEqual(listed.days, 7)

    def test_create_forces_test_mode(self):
        """Requirements: FR-OA2-0001. A rule created with test_mode False still starts in test mode."""
        rule = self._rule(test_mode=False)
        self.assertTrue(rule.test_mode)

    def test_rule_without_trigger_refused(self):
        """Requirements: FR-OA2-0001. SC-OA2-0001-1 Rule without trigger: refused."""
        vals = self._vals()
        del vals['trigger']
        self._refused(lambda: self.env['osa3.automation.rule'].with_user(self.rae).create(vals))

    def test_copy_resets_test_mode_and_dates(self):
        """Requirements: FR-OA2-0001. A copy of a live rule is in test mode with cleared dates."""
        rule = self._rule()
        now = Datetime.now()
        rule.sudo().write({'last_test_date': now, 'last_run_date': now})
        rule.sudo().write({'test_mode': False})
        copy = rule.copy()
        self.assertTrue(copy.test_mode)
        self.assertFalse(copy.last_test_date)
        self.assertFalse(copy.last_run_date)

    def test_negative_thresholds_refused(self):
        """Requirements: FR-OA2-0001. Days 0, amount -1 and deadline 0 are refused."""
        for extra in ({'days': 0}, {'amount': -1}, {'deadline_hours': 0}):
            with self.subTest(extra=extra):
                self._refused(lambda: self._rule(**extra))

    def test_trigger_of_missing_app_refused(self):
        """Requirements: NFR-OA2-0005. uncollected_pickup refused when fulfillment is not installed."""
        if 'osa3.fulfillment.task' in self.env.registry:
            self.skipTest('store fulfillment is installed')
        self._refused(lambda: self._rule(trigger='uncollected_pickup'))

    # -- SC-OA2-0002-1 ---------------------------------------------------
    def test_change_audited(self):
        """Requirements: FR-OA2-0002. SC-OA2-0002-1 Change audited: Rae, time, 7 and 5."""
        rule = self._rule()
        before = self._last_audit_id()
        rule.with_user(self.rae).write({'days': 5})
        self.env.flush_all()
        events = self.env['base.audit.log'].sudo().search([('id', '>', before)])
        self.assertTrue(events, 'no audit event written for the change')
        text, users = [], set()
        for ev in events:
            for name, field in ev._fields.items():
                if field.type in ('char', 'text', 'selection', 'html', 'integer', 'json'):
                    text.append(str(ev[name]))
                elif field.type == 'many2one' and field.comodel_name == 'res.users':
                    users.add(ev[name].id)
        blob = ' '.join(text)
        self.assertIn(self.rae.id, users)
        self.assertRegex(blob, r'\b7\b')
        self.assertRegex(blob, r'\b5\b')
        self.assertTrue(all(ev.create_date for ev in events))

    def test_supervisor_cannot_write(self):
        """Requirements: FR-OA2-0002. SC-OA2-0002-1 Supervisor cannot change."""
        rule = self._rule()
        with self.assertRaises(AccessError), mute_logger('odoo.addons.base.models.ir_rule'):
            rule.with_user(self.bob).write({'days': 3})

    def test_supervisor_cannot_create(self):
        """Requirements: FR-OA2-0002. A supervisor cannot create a rule."""
        with self.assertRaises(AccessError), mute_logger('odoo.addons.base.models.ir_rule'):
            self.env['osa3.automation.rule'].with_user(self.bob).with_company(self.company).create(self._vals())

    def test_supervisor_reads_own_store_rule_only(self):
        """Requirements: FR-OA2-0002. SC-OA2-0002-1 Supervisor reads the Downtown rule, not a Mall-only one."""
        own = self._rule()
        other = self._rule(name='Mall only', store_ids=[(6, 0, self.mall.ids)])
        seen = self.env['osa3.automation.rule'].with_user(self.bob).search(
            [('id', 'in', (own | other).ids)])
        self.assertIn(own, seen)
        self.assertNotIn(other, seen)

    def test_rule_unlink_refused_for_everyone(self):
        """Requirements: FR-OA2-0001. No access row allows unlink."""
        rule = self._rule()
        with self.assertRaises(AccessError), mute_logger('odoo.addons.base.models.ir_rule'):
            rule.with_user(self.rae).unlink()

    # -- SC-OA2-0016-1 ---------------------------------------------------
    def test_refund_action_refused(self):
        """Requirements: FR-OA2-0016, BR-OA2-0001. SC-OA2-0016-1 Refund action refused."""
        self._refused(lambda: self._rule(name='Auto refund', action_refund=True))
        self.assertFalse(self.env['osa3.automation.rule'].search([('name', '=', 'Auto refund')]))

    def test_cancel_action_by_direct_call_refused(self):
        """Requirements: FR-OA2-0016, BR-OA2-0001. SC-OA2-0016-1 Cancel action by a direct server call."""
        rule = self._rule()
        self._refused(lambda: rule.sudo().write({'action_cancel_order': True}))
        self.assertTrue(rule.action_activity)

    def test_allowed_action_saved(self):
        """Requirements: FR-OA2-0016. SC-OA2-0016-1 Allowed action: the rule is saved."""
        rule = self._rule(action_activity=True)
        self.assertTrue(rule.id)
        self.assertTrue(rule.action_activity)

    def test_zero_actions_refused(self):
        """Requirements: FR-OA2-0016. A rule with none of the four actions is refused."""
        self._refused(lambda: self._rule(action_activity=False))

    # -- SC-OA2-0021-1 ---------------------------------------------------
    def test_go_live_after_test_run(self):
        """Requirements: FR-OA2-0021. SC-OA2-0021-1 Live after a test run, audited."""
        rule = self._rule()
        rule.sudo().write({'last_test_date': Datetime.now()})
        before = self._last_audit_id()
        rule.with_user(self.rae).action_go_live()
        self.assertFalse(rule.test_mode)
        self.env.flush_all()
        events = self.env['base.audit.log'].sudo().search([('id', '>', before)])
        self.assertTrue(events, 'no audit event for the switch')
        blob = ' '.join(str(ev[n]) for ev in events for n, f in ev._fields.items()
                        if f.type in ('char', 'text', 'selection'))
        self.assertIn('automation_live', blob)

    def test_go_live_without_test_run_refused(self):
        """Requirements: FR-OA2-0021. No test run logged: refused with 'Run a test first'."""
        rule = self._rule()
        with self.assertRaisesRegex(UserError, 'Run a test first'):
            with self.env.cr.savepoint():
                rule.with_user(self.rae).action_go_live()
        self.assertTrue(rule.test_mode)

    def test_go_live_refused_after_change_since_test(self):
        """Requirements: FR-OA2-0021. SC-OA2-0021-1 Changed after the test run: refused."""
        rule = self._rule()
        rule.sudo().write({'last_test_date': Datetime.now()})
        rule.with_user(self.rae).write({'days': 3})
        rule.invalidate_recordset()
        self.assertGreaterEqual(rule.last_change_date, rule.last_test_date)
        with self.assertRaisesRegex(UserError, 'Run a test first'):
            with self.env.cr.savepoint():
                rule.with_user(self.rae).action_go_live()
        self.assertTrue(rule.test_mode)

    def test_supervisor_cannot_go_live(self):
        """Requirements: FR-OA2-0002, FR-OA2-0021. Server-side group check on the button."""
        rule = self._rule()
        rule.sudo().write({'last_test_date': Datetime.now()})
        self._refused(lambda: rule.with_user(self.bob).action_go_live())
        self.assertTrue(rule.test_mode)

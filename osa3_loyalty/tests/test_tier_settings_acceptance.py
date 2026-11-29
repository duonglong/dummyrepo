"""Acceptance tests of T-002 (tiers, rounding, limits, managers-only audited settings).

Requirements: FR-OL-0014, FR-OL-0024 (also FR-OL-0001, FR-OL-0003, FR-OL-0018, NFR-OL-0003).
Scenarios: SC-OL-0014-1, SC-OL-0024-1.

The design names no form or dialog for these screens' fields beyond the program form page, so
the tests call the model (create/write) as the named user; the form wiring, readonly states and
menu are left to the build (UX-OL-004). Hub names (groups, audit model) are reached through the
registry and xml ids so a test fails at run time, not at import.
"""
import re

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

HUB = 'omnichannel_sales_and_pos_management_hub_3'
REFUSALS = (ValidationError, UserError, IntegrityError, AccessError)
ADMIN_GROUP_NAMES = ('group_osa3_admin', 'group_osa3_hub_admin', 'group_osa3_administrator')


@tagged('post_install', '-at_install')
class TestTierSettingsAcceptance(TransactionCase):
    """Requirements: FR-OL-0014, FR-OL-0024, FR-OL-0001, FR-OL-0003, FR-OL-0018, NFR-OL-0003."""

    @classmethod
    def _hub_group(cls, *names):
        for name in names:
            group = cls.env.ref(f'{HUB}.{name}', raise_if_not_found=False)
            if group:
                return group
        raise AssertionError(f'none of the hub groups {names} exists')

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.retail = cls.env['res.company'].create({'name': 'Retail Co'})
        cls.other = cls.env['res.company'].create({'name': 'Other Co'})
        base_group = cls.env.ref('base.group_user')

        def make_user(name, groups, companies):
            return Users.create({
                'name': name, 'login': name.lower(),
                'company_id': companies[0].id,
                'company_ids': [(6, 0, [c.id for c in companies])],
                'group_ids': [(6, 0, [base_group.id] + [g.id for g in groups])],
            })

        cls.rae = make_user('Rae', [cls._hub_group('group_osa3_manager')], [cls.retail])
        cls.ada = make_user('Ada', [cls._hub_group(*ADMIN_GROUP_NAMES)], [cls.retail])
        cls.bob = make_user('Bob', [cls._hub_group('group_osa3_supervisor')], [cls.retail])
        cls.oli = make_user('Oli', [cls._hub_group('group_osa3_manager')], [cls.other])
        cls.club = cls._make_program('Club', cls.retail)
        cls.other_club = cls._make_program('Other Club', cls.other)

    @classmethod
    def _make_program(cls, name, company):
        return cls.env['loyalty.program'].with_company(company).create({
            'name': name, 'program_type': 'loyalty', 'company_id': company.id,
            'applies_on': 'both', 'trigger': 'auto',
            'rule_ids': [(0, 0, {'reward_point_mode': 'money', 'reward_point_amount': 1,
                                 'minimum_amount': 0})],
            'reward_ids': [(0, 0, {'reward_type': 'discount', 'discount': 10,
                                   'discount_mode': 'percent',
                                   'discount_applicability': 'order',
                                   'required_points': 10})],
        })

    # -- helpers ---------------------------------------------------------
    def _tier_model(self, user=None):
        return self.env['osa3.tier'].with_user(user or self.rae).with_company(self.retail)

    def _tier(self, name, threshold, window=12, program=None, user=None, **extra):
        vals = {'name': name, 'program_id': (program or self.club).id,
                'threshold': threshold, 'window_months': window}
        vals.update(extra)
        return self._tier_model(user).create(vals)

    def _last_audit_id(self):
        self.env.flush_all()
        return self.env['base.audit.log'].sudo().search([], order='id desc', limit=1).id or 0

    def _audit_text(self, since):
        self.env.flush_all()
        events = self.env['base.audit.log'].sudo().search([('id', '>', since)])
        text, users = [], set()
        for ev in events:
            for name, field in ev._fields.items():
                if field.type in ('char', 'text', 'selection', 'html', 'integer', 'json'):
                    text.append(str(ev[name]))
                elif field.type == 'many2one' and field.comodel_name == 'res.users':
                    users.add(ev[name].id)
        return events, ' '.join(text), users

    # -- SC-OL-0014-1 Tiers saved ------------------------------------------
    def test_tiers_listed_by_threshold(self):
        """Requirements: FR-OL-0014. SC-OL-0014-1 Tiers saved: listed in order of threshold."""
        self._tier('Gold', 1000.00, 12)
        self._tier('Silver', 0.0, 12)
        self.assertEqual(self.club.osa3_tier_ids.mapped('name'), ['Silver', 'Gold'])
        self.assertEqual(self.club.osa3_tier_ids.mapped('window_months'), [12, 12])

    def test_same_threshold_refused(self):
        """Requirements: FR-OL-0014. SC-OL-0014-1 Same threshold: the save is refused with the reason."""
        self._tier('Gold', 1000.00)
        with self.assertRaises(ValidationError) as ctx, self.env.cr.savepoint(), \
                mute_logger('odoo.sql_db'):
            self._tier('Platinum', 1000.00)
        self.assertIn('already uses the threshold', str(ctx.exception))

    def test_same_threshold_allowed_once_archived(self):
        """Requirements: FR-OL-0014. Uniqueness is among active tiers: an archived one frees it."""
        gold = self._tier('Gold', 1000.00)
        gold.write({'active': False})
        platinum = self._tier('Platinum', 1000.00)
        self.assertTrue(platinum.active)

    def test_same_threshold_other_program_allowed(self):
        """Requirements: FR-OL-0014. The same threshold on another program is not a clash."""
        self._tier('Gold', 1000.00)
        other = self._make_program('Second', self.retail)
        self.assertTrue(self._tier('Gold', 1000.00, program=other))

    def test_window_zero_refused(self):
        """Requirements: FR-OL-0014. SC-OL-0014-1 Window too short: 0 months is refused."""
        with self.assertRaises(REFUSALS), self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
            self._tier('Silver', 0.0, window=0)

    def test_window_zero_refused_on_write(self):
        """Requirements: FR-OL-0014. Setting the window of a saved tier to 0 is refused."""
        silver = self._tier('Silver', 0.0, window=12)
        with self.assertRaises(REFUSALS), self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
            silver.write({'window_months': 0})
            self.env.flush_all()
        self.assertEqual(silver.window_months, 12)

    def test_window_one_month_accepted(self):
        """Requirements: FR-OL-0014. Boundary: a window of exactly 1 month is allowed."""
        self.assertEqual(self._tier('Quick', 10.0, window=1).window_months, 1)

    def test_negative_threshold_refused(self):
        """Requirements: FR-OL-0014. Boundary: threshold just below 0 is refused; 0 is the entry tier."""
        self.assertTrue(self._tier('Entry', 0.0))
        with self.assertRaises(REFUSALS), self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
            self._tier('Below', -0.01)

    def test_tiers_not_copied_with_program(self):
        """Requirements: FR-OL-0014. Design: osa3_tier_ids is not copied with the program."""
        self._tier('Silver', 0.0)
        clone = self.club.copy({'name': 'Club copy'})
        self.assertFalse(clone.osa3_tier_ids)

    # -- SC-OL-0024-1 -----------------------------------------------------
    def test_rounding_default_down(self):
        """Requirements: FR-OL-0003. A program rounds down unless set otherwise."""
        self.assertEqual(self.club.osa3_rounding, 'down')

    def test_manager_rounding_change_audited(self):
        """Requirements: FR-OL-0024. SC-OL-0024-1 Manager changes rounding: saved, one audit event old/new."""
        before = self._last_audit_id()
        self.club.with_user(self.rae).with_company(self.retail).write({'osa3_rounding': 'nearest'})
        self.assertEqual(self.club.osa3_rounding, 'nearest')
        events, text, users = self._audit_text(before)
        self.assertEqual(len(events), 1, 'exactly one audit event per change')
        self.assertIn('policy_edit', text)
        self.assertIn('down', text)
        self.assertIn('nearest', text)
        self.assertIn(self.rae.id, users)

    def test_administrator_rounding_change_allowed(self):
        """Requirements: FR-OL-0024. Hub administrators may change the rounding too."""
        self.club.with_user(self.ada).with_company(self.retail).write({'osa3_rounding': 'up'})
        self.assertEqual(self.club.osa3_rounding, 'up')

    def test_supervisor_rounding_change_refused(self):
        """Requirements: FR-OL-0024. Supervisors read only: the write is refused, value and audit unchanged."""
        before = self._last_audit_id()
        with self.assertRaises(REFUSALS), self.env.cr.savepoint():
            self.club.with_user(self.bob).with_company(self.retail).write({'osa3_rounding': 'up'})
        self.assertEqual(self.club.osa3_rounding, 'down')
        events, _text, _users = self._audit_text(before)
        self.assertFalse(events)

    def test_supervisor_refusal_says_why(self):
        """Requirements: FR-OL-0024. UX-OL-004: the refusal names managers and administrators."""
        with self.assertRaises(REFUSALS) as ctx, self.env.cr.savepoint():
            self.club.with_user(self.bob).with_company(self.retail).write({'osa3_rounding': 'up'})
        self.assertRegex(str(ctx.exception), re.compile(r'managers and administrators', re.I))

    def test_supervisor_tier_threshold_change_refused(self):
        """Requirements: FR-OL-0024. SC-OL-0024-1 Supervisor edits a tier: refused, threshold unchanged."""
        gold = self._tier('Gold', 1000.00)
        with self.assertRaises(REFUSALS), self.env.cr.savepoint():
            gold.with_user(self.bob).with_company(self.retail).write({'threshold': 900.00})
            self.env.flush_all()
        self.assertEqual(gold.threshold, 1000.00)

    def test_supervisor_cannot_create_tier(self):
        """Requirements: FR-OL-0024. Supervisors cannot create a tier."""
        with self.assertRaises(REFUSALS), self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
            self._tier('Sneaky', 5.0, user=self.bob)

    def test_tier_change_audited(self):
        """Requirements: FR-OL-0024. A manager's tier edit writes an audit event with old and new value."""
        gold = self._tier('Gold', 1000.00)
        before = self._last_audit_id()
        gold.with_user(self.rae).with_company(self.retail).write({'threshold': 1500.00})
        events, text, users = self._audit_text(before)
        self.assertTrue(events, 'no audit event for the tier change')
        self.assertIn('1000', text)
        self.assertIn('1500', text)
        self.assertIn(self.rae.id, users)

    def test_tier_creation_audited(self):
        """Requirements: FR-OL-0024. Creating a tier writes an audit event."""
        before = self._last_audit_id()
        self._tier('Gold', 1000.00)
        events, _text, _users = self._audit_text(before)
        self.assertTrue(events, 'no audit event for the tier creation')

    def test_manager_rule_limit_audited_and_saved(self):
        """Requirements: FR-OL-0024, FR-OL-0001. A manager sets a rule's campaign limit: saved and audited."""
        rule = self.club.rule_ids[0]
        before = self._last_audit_id()
        rule.with_user(self.rae).with_company(self.retail).write({
            'osa3_campaign_name': 'Winter',
            'osa3_campaign_date_from': '2026-12-01',
            'osa3_campaign_date_to': '2026-12-31',
        })
        self.assertEqual(rule.osa3_campaign_name, 'Winter')
        events, text, _users = self._audit_text(before)
        self.assertTrue(events, 'no audit event for the rule limit')
        self.assertIn('Winter', text)

    def test_supervisor_rule_limit_refused(self):
        """Requirements: FR-OL-0024. A supervisor cannot set a rule limit."""
        rule = self.club.rule_ids[0]
        with self.assertRaises(REFUSALS), self.env.cr.savepoint():
            rule.with_user(self.bob).with_company(self.retail).write({'osa3_campaign_name': 'X'})
        self.assertFalse(rule.osa3_campaign_name)

    def test_manager_reward_tier_limit_audited(self):
        """Requirements: FR-OL-0024, FR-OL-0018. A manager limits a reward to a tier: saved and audited."""
        gold = self._tier('Gold', 1000.00)
        reward = self.club.reward_ids[0]
        before = self._last_audit_id()
        reward.with_user(self.rae).with_company(self.retail).write({'osa3_tier_ids': [(6, 0, gold.ids)]})
        self.assertEqual(reward.osa3_tier_ids, gold)
        events, _text, _users = self._audit_text(before)
        self.assertTrue(events, 'no audit event for the reward tier limit')

    def test_supervisor_reward_tier_limit_refused(self):
        """Requirements: FR-OL-0024. A supervisor cannot limit a reward to a tier."""
        gold = self._tier('Gold', 1000.00)
        reward = self.club.reward_ids[0]
        with self.assertRaises(REFUSALS), self.env.cr.savepoint():
            reward.with_user(self.bob).with_company(self.retail).write(
                {'osa3_tier_ids': [(6, 0, gold.ids)]})
        self.assertFalse(reward.osa3_tier_ids)

    def test_can_edit_flag_follows_group(self):
        """Requirements: FR-OL-0024. osa3_can_edit_loyalty is true for managers, false for supervisors."""
        club = self.club.with_company(self.retail)
        self.assertTrue(club.with_user(self.rae).osa3_can_edit_loyalty)
        self.assertFalse(club.with_user(self.bob).osa3_can_edit_loyalty)

    # -- rule and reward limits (FR-OL-0001, FR-OL-0018) ---------------------
    def test_rule_campaign_dates_reversed_refused(self):
        """Requirements: FR-OL-0001. Campaign from after to is refused."""
        rule = self.club.rule_ids[0]
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            rule.with_user(self.rae).with_company(self.retail).write({
                'osa3_campaign_date_from': '2026-12-31',
                'osa3_campaign_date_to': '2026-12-01'})
            self.env.flush_all()

    def test_rule_campaign_single_day_accepted(self):
        """Requirements: FR-OL-0001. Boundary: from equal to to is allowed (both ends included)."""
        rule = self.club.rule_ids[0]
        rule.with_user(self.rae).with_company(self.retail).write({
            'osa3_campaign_date_from': '2026-12-31', 'osa3_campaign_date_to': '2026-12-31'})
        self.assertEqual(str(rule.osa3_campaign_date_from), '2026-12-31')

    def test_rule_tier_of_other_program_refused(self):
        """Requirements: FR-OL-0001. A rule can only be limited to tiers of its own program."""
        foreign = self._tier('Foreign', 0.0, program=self.other_club, user=self.oli)
        rule = self.club.rule_ids[0]
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            rule.with_user(self.rae).with_company(self.retail).write(
                {'osa3_tier_ids': [(6, 0, foreign.ids)]})
            self.env.flush_all()

    def test_rule_tier_of_own_program_accepted(self):
        """Requirements: FR-OL-0001. A tier of the rule's own program is accepted."""
        gold = self._tier('Gold', 1000.00)
        rule = self.club.rule_ids[0]
        rule.with_user(self.rae).with_company(self.retail).write({'osa3_tier_ids': [(6, 0, gold.ids)]})
        self.assertEqual(rule.osa3_tier_ids, gold)

    def test_rule_limit_fields_not_copied_for_tiers(self):
        """Requirements: FR-OL-0001, FR-OL-0018. Tier limits of rule and reward are not copied."""
        gold = self._tier('Gold', 1000.00)
        rule = self.club.rule_ids[0]
        reward = self.club.reward_ids[0]
        rule.with_user(self.rae).with_company(self.retail).write({'osa3_tier_ids': [(6, 0, gold.ids)]})
        reward.with_user(self.rae).with_company(self.retail).write({'osa3_tier_ids': [(6, 0, gold.ids)]})
        self.assertFalse(rule.copy().osa3_tier_ids)
        self.assertFalse(reward.copy().osa3_tier_ids)

    # -- NFR-OL-0003 / BR-OL-0005 --------------------------------------------
    def test_tier_company_isolation(self):
        """Requirements: NFR-OL-0003, BR-OL-0005. A user of Other Co finds no tier of Retail Co."""
        gold = self._tier('Gold', 1000.00)
        found = self.env['osa3.tier'].with_user(self.oli).with_company(self.other).search(
            [('id', '=', gold.id)])
        self.assertFalse(found)
        self.assertFalse(self.env['osa3.tier'].with_user(self.oli).with_company(self.other).search(
            [('program_id', '=', self.club.id)]))

    def test_tier_direct_read_of_other_company_refused(self):
        """Requirements: NFR-OL-0003. A direct read of another company's tier is refused."""
        gold = self._tier('Gold', 1000.00)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            gold.with_user(self.oli).with_company(self.other).read(['name'])

    def test_tier_company_follows_program(self):
        """Requirements: BR-OL-0005. A tier's company is the company of its program."""
        gold = self._tier('Gold', 1000.00)
        self.assertEqual(gold.company_id, self.retail)

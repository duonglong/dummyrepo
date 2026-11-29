"""Acceptance tests of T-001 (provider register).

Requirements: FR-OI-0001, NFR-OI-0003, NFR-OI-0004. Scenario: SC-OI-0001-1.

The register scenario saves a provider through the form: the Form helper is used
for 'Register a marketplace' (the design names the fields code, name, kind,
channel, warehouse). The other steps are plain model calls: the 'New address key'
button and view wiring are left to the build. Hub names are reached through the
registry and xml ids so a test fails at run time, not at import.
"""
import re

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools import mute_logger

HUB = 'omnichannel_sales_and_pos_management_hub_3'
REFUSALS = (ValidationError, UserError, IntegrityError, AccessError)
ADMIN_GROUP_NAMES = ('group_osa3_admin', 'group_osa3_hub_admin', 'group_osa3_administrator')


@tagged('post_install', '-at_install')
class TestProviderAcceptance(TransactionCase):
    """Requirements: FR-OI-0001, NFR-OI-0003, NFR-OI-0004. SC-OI-0001-1."""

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
        cls.channel = cls.env['osa3.channel'].create(
            {'name': 'Marketplace', 'code': 'MARKETPLACE', 'kind': 'outside',
             'company_id': cls.retail.id})
        cls.other_channel = cls.env['osa3.channel'].create(
            {'name': 'Other Marketplace', 'code': 'OMARKET', 'kind': 'outside',
             'company_id': cls.other.id})
        Warehouse = cls.env['stock.warehouse']
        cls.wh = Warehouse.create(
            {'name': 'Central', 'code': 'WHC', 'company_id': cls.retail.id})
        cls.other_wh = Warehouse.create(
            {'name': 'Other WH', 'code': 'WHO', 'company_id': cls.other.id})
        base_group = cls.env.ref('base.group_user')
        admin_group = cls._hub_group(*ADMIN_GROUP_NAMES)

        def make_user(name, groups, companies):
            return Users.create({
                'name': name, 'login': name.lower(),
                'company_id': companies[0].id,
                'company_ids': [(6, 0, [c.id for c in companies])],
                'group_ids': [(6, 0, [base_group.id] + [g.id for g in groups])],
            })

        cls.ada = make_user('Ada', [admin_group], [cls.retail])
        cls.rae = make_user('Rae', [cls.env.ref(f'{HUB}.group_osa3_manager')], [cls.retail])
        cls.oli = make_user('Oli', [admin_group], [cls.other])
        cls.sysadmin = make_user('Sysadm', [cls.env.ref('base.group_system')],
                                 [cls.retail, cls.other])

    def _vals(self, **extra):
        vals = {
            'code': 'MKT', 'name': 'Marketplace', 'kind': 'sales_channel',
            'company_id': self.retail.id, 'channel_id': self.channel.id,
            'warehouse_id': self.wh.id,
        }
        vals.update(extra)
        return vals

    def _provider(self, user=None, **extra):
        Provider = self.env['osa3.integration.provider'].with_user(user or self.ada)
        return Provider.with_company(self.retail).create(self._vals(**extra))

    def _refused(self, func):
        with self.assertRaises(REFUSALS), mute_logger('odoo.sql_db', 'odoo.models'):
            with self.env.cr.savepoint():
                func()

    # -- Register a marketplace -------------------------------------------
    def test_register_marketplace_listed_with_default_and_audit(self):
        """Requirements: FR-OI-0001. SC-OI-0001-1 Register a marketplace (through the form)."""
        Audit = self.env['base.audit.log'].sudo()
        self.env.flush_all()
        before = set(Audit.search([]).ids)
        Provider = self.env['osa3.integration.provider'].with_user(self.ada).with_company(self.retail)
        form = Form(Provider)
        form.code = 'MKT'
        form.name = 'Marketplace'
        form.kind = 'sales_channel'
        form.channel_id = self.channel
        form.warehouse_id = self.wh
        provider = form.save()
        self.env.flush_all()
        listed = Provider.search([('code', '=', 'MKT')])
        self.assertEqual(listed, provider)
        self.assertEqual(provider.company_id, self.retail)
        self.assertEqual(provider.max_retries, 5)
        self.assertTrue(provider.active)
        self.assertRegex(provider.route_key, r'^[0-9a-f]{32}$')
        new = Audit.search([('id', 'not in', list(before))])
        self.assertTrue(new, 'saving a provider writes an audit event')
        users = set()
        for rec in new:
            for name, field in rec._fields.items():
                if field.type == 'many2one' and field.comodel_name == 'res.users':
                    users.add(rec[name].id)
        self.assertIn(self.ada.id, users, 'the audit event names the saver Ada')

    def test_route_keys_differ_and_cannot_be_chosen(self):
        """Requirements: FR-OI-0001. The call address key is random 32 hex and unique."""
        first = self._provider()
        second = self._provider(code='MKT2')
        self.assertRegex(first.route_key, r'^[0-9a-f]{32}$')
        self.assertNotEqual(first.route_key, second.route_key)

    # -- Code reused in one company ----------------------------------------
    def test_code_reused_in_company_refused_with_message(self):
        """Requirements: FR-OI-0001. SC-OI-0001-1 Code reused in one company."""
        self._provider()
        with self.assertRaises(ValidationError) as ctx, mute_logger('odoo.sql_db', 'odoo.models'):
            with self.env.cr.savepoint():
                self._provider()
        self.assertIn('Code MKT is already used in Retail Co', str(ctx.exception))

    def test_same_code_in_other_company_allowed(self):
        """Requirements: FR-OI-0001. A code is unique per company, not globally."""
        self._provider()
        other = self.env['osa3.integration.provider'].with_user(self.oli).with_company(self.other).create(
            self._vals(company_id=self.other.id, channel_id=self.other_channel.id,
                       warehouse_id=self.other_wh.id))
        self.assertEqual(other.code, 'MKT')

    # -- Warehouse of another company --------------------------------------
    def test_warehouse_of_other_company_refused(self):
        """Requirements: FR-OI-0001. SC-OI-0001-1 Warehouse of another company."""
        self._refused(lambda: self._provider(code='MKT2', warehouse_id=self.other_wh.id))

    def test_channel_of_other_company_refused(self):
        """Requirements: FR-OI-0001. The outside channel must belong to the provider's company."""
        self._refused(lambda: self._provider(channel_id=self.other_channel.id))

    def test_sales_channel_needs_warehouse(self):
        """Requirements: FR-OI-0001. A sales channel provider without a warehouse is refused; a carrier needs none."""
        self._refused(lambda: self._provider(warehouse_id=False))
        carrier = self._provider(code='CAR', kind='carrier', warehouse_id=False)
        self.assertFalse(carrier.warehouse_id)

    def test_max_retries_boundaries(self):
        """Requirements: FR-OI-0001. Retry limit 0 and 10 are accepted, 11 and -1 refused."""
        self.assertEqual(self._provider(code='R0', max_retries=0).max_retries, 0)
        self.assertEqual(self._provider(code='R10', max_retries=10).max_retries, 10)
        self._refused(lambda: self._provider(code='R11', max_retries=11))
        self._refused(lambda: self._provider(code='RM1', max_retries=-1))

    # -- Manager reads the secret ------------------------------------------
    def test_manager_does_not_see_secret_and_cannot_write(self):
        """Requirements: FR-OI-0001, NFR-OI-0003. SC-OI-0001-1 Manager reads the secret."""
        provider = self._provider()
        as_rae = provider.with_user(self.rae)
        self.assertEqual(as_rae.code, 'MKT')
        self.assertNotIn('secret', as_rae.fields_get())
        with self.assertRaises(AccessError):
            as_rae.read(['secret'])
        with self.assertRaises(AccessError):
            as_rae.write({'name': 'Changed'})

    def test_secret_is_write_only_and_kept_in_settings(self):
        """Requirements: NFR-OI-0003. Secret stored only as a system setting; never read back."""
        provider = self._provider()
        self.assertFalse(provider.has_secret)
        provider.with_user(self.sysadmin).write({'secret': 'abc-secret-value'})
        self.env.flush_all()
        key = f'osa3_integrations.provider_secret.{provider.id}'
        self.assertEqual(self.env['ir.config_parameter'].sudo().get_param(key), 'abc-secret-value')
        self.assertFalse(provider.with_user(self.sysadmin).secret)
        self.assertFalse(provider.sudo().secret)
        self.assertTrue(provider.sudo().has_secret)
        self.assertTrue(provider.with_user(self.ada).has_secret)
        with self.assertRaises(AccessError):
            provider.with_user(self.rae).read(['secret'])

    def test_hub_administrator_without_system_right_cannot_set_secret(self):
        """Requirements: FR-OI-0001. Only system administrators read or replace the secret."""
        provider = self._provider()
        with self.assertRaises(AccessError):
            provider.with_user(self.ada).write({'secret': 'nope'})

    def test_secret_not_on_provider_row(self):
        """Requirements: NFR-OI-0003. The provider table holds no secret column and no secret value."""
        provider = self._provider()
        provider.with_user(self.sysadmin).write({'secret': 'zz-top-secret-zz'})
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'osa3_integration_provider'")
        columns = {row[0] for row in self.env.cr.fetchall()}
        self.assertTrue(columns, 'provider table exists')
        self.assertNotIn('secret', columns)
        self.env.cr.execute('SELECT p::text FROM osa3_integration_provider p')
        self.assertFalse(any('zz-top-secret-zz' in row[0] for row in self.env.cr.fetchall()))

    # -- Access and isolation -----------------------------------------------
    def test_no_one_deletes_a_provider(self):
        """Requirements: FR-OI-0001. No unlink for anyone, hub administrator included."""
        provider = self._provider()
        with self.assertRaises(AccessError):
            provider.with_user(self.ada).unlink()

    def test_company_isolation_by_read_and_search(self):
        """Requirements: NFR-OI-0004. SC-OI-0001-1 (isolation). An administrator of Other Co cannot read Retail Co's provider."""
        provider = self._provider()
        as_oli = provider.with_user(self.oli).with_company(self.other)
        with self.assertRaises(AccessError):
            as_oli.read(['code'])
        found = self.env['osa3.integration.provider'].with_user(self.oli).with_company(
            self.other).search([('id', '=', provider.id)])
        self.assertFalse(found)

    def test_only_hub_administrator_creates(self):
        """Requirements: FR-OI-0001. A manager reads providers but cannot create one."""
        self._refused(lambda: self._provider(user=self.rae, code='MKT9'))

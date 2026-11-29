"""Acceptance tests of T-002 (signed intake door, events, refused calls, event access).

Requirements: BR-OI-0001, BR-OI-0002, FR-OI-0002, FR-OI-0003, FR-OI-0004,
FR-OI-0005, FR-OI-0006, FR-OI-0015. Scenarios: SC-OI-0003-1, SC-OI-0004-1,
SC-OI-0005-1, SC-OI-0006-1, SC-OI-0015-1, and the first part of SC-OI-0002-1
(signed call stored and answered accepted; applying it is T-003).

No form or dialog is involved: calls arrive over HTTP and event screens are
left to the build. A manager opening an event without its content is tested as
field access (payload refused, state and error readable).
"""
import hashlib
import hmac
import json
import logging
import time

from psycopg2 import IntegrityError

from odoo import SUPERUSER_ID
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

HUB = 'omnichannel_sales_and_pos_management_hub_3'
REFUSALS = (ValidationError, UserError, IntegrityError, AccessError)
ADMIN_GROUP_NAMES = ('group_osa3_admin', 'group_osa3_hub_admin', 'group_osa3_administrator')
SECRET = 'intake-test-secret-1'
MARKER = 'BODYMARKER-Zq7'
MAX_BODY = 1048576


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001 - a bad log record is not the test's concern
            pass


@tagged('post_install', '-at_install')
class TestIntake(HttpCase):
    """Requirements: FR-OI-0002 to FR-OI-0006, BR-OI-0001."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.retail = cls.env['res.company'].create({'name': 'Retail Co'})
        cls.other = cls.env['res.company'].create({'name': 'Other Co'})
        cls.channel = cls.env['osa3.channel'].create(
            {'name': 'Marketplace', 'code': 'MARKETPLACE', 'kind': 'outside',
             'company_id': cls.retail.id})
        cls.wh = cls.env['stock.warehouse'].create(
            {'name': 'Central', 'code': 'WHC', 'company_id': cls.retail.id})
        cls.provider = cls._make_provider('MKT')
        cls.shopx = cls._make_provider('SHOPX')

    @classmethod
    def _make_provider(cls, code):
        provider = cls.env['osa3.integration.provider'].sudo().create({
            'code': code, 'name': code, 'kind': 'sales_channel',
            'company_id': cls.retail.id, 'channel_id': cls.channel.id,
            'warehouse_id': cls.wh.id,
        })
        cls.env['ir.config_parameter'].sudo().set_param(
            f'osa3_integrations.provider_secret.{provider.id}', SECRET)
        return provider

    # -- helpers ------------------------------------------------------------
    def _body(self, key='k-55', ref='MKT-55', kind='order', data=None, size=None):
        payload = {'key': key, 'kind': kind, 'ref': ref,
                   'data': data if data is not None else {'note': MARKETPLACE_NOTE}}
        raw = json.dumps(payload, separators=(',', ':')).encode()
        if size is not None:
            pad = size - len(raw) - len(',"pad":""') + 0
            payload['pad'] = 'x' * pad
            raw = json.dumps(payload, separators=(',', ':')).encode()
            self.assertEqual(len(raw), size)
        return raw

    def _sign(self, ts, raw, secret=SECRET):
        return hmac.new(secret.encode(), str(ts).encode() + b'.' + raw, hashlib.sha256).hexdigest()

    def _post(self, raw, provider=None, age=0, signature=None, timestamp=True, route_key=None,
              secret=SECRET):
        provider = provider or self.provider
        ts = int(time.time()) - age
        headers = {'Content-Type': 'application/json'}
        if timestamp:
            headers['X-Osa3-Timestamp'] = str(ts)
        if signature is None:
            signature = self._sign(ts, raw, secret)
        if signature:
            headers['X-Osa3-Signature'] = signature
        url = f'/osa3/integrations/in/{route_key or provider.route_key}'
        return self.url_open(url, data=raw, headers=headers)

    def _events(self, provider=None, key=None):
        self.env.flush_all()
        domain = [('provider_id', '=', (provider or self.provider).id)]
        if key:
            domain.append(('unique_key', '=', key))
        return self.env['osa3.integration.event'].sudo().with_context(active_test=False).search(domain)

    def _refusals(self):
        self.env.flush_all()
        return self.env['osa3.integration.refusal'].sudo().search([])

    def _assert_refused(self, response, status, reason):
        self.assertEqual(response.status_code, status)
        refusals = self._refusals()
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals.reason, reason)
        self.assertFalse(self._events(), 'a refused call stores no event')
        self.env.cr.execute('SELECT r::text FROM osa3_integration_refusal r')
        for row in self.env.cr.fetchall():
            self.assertNotIn(MARKER, row[0], 'a refusal never holds the call content')
        self.assertNotIn(MARKER, response.text)
        return refusals

    # -- SC-OI-0002-1 (first part): signed call stored ----------------------
    def test_valid_call_stored_and_accepted(self):
        """Requirements: FR-OI-0002. SC-OI-0002-1 Signed order call stored: accepted, one event received."""
        raw = self._body()
        response = self._post(raw)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {'status': 'accepted'})
        event = self._events()
        self.assertEqual(len(event), 1)
        self.assertEqual(event.state, 'received')
        self.assertEqual(event.kind, 'order')
        self.assertEqual(event.outside_ref, 'MKT-55')
        self.assertEqual(event.unique_key, 'k-55')
        self.assertEqual(event.company_id, self.retail)
        self.assertTrue(event.received_date)
        self.assertEqual(event.content_hash, hashlib.sha256(raw).hexdigest())
        self.assertEqual(event.payload, raw.decode())
        self.assertFalse(self._refusals())

    # -- SC-OI-0003-1 ------------------------------------------------------
    def test_wrong_signature_refused(self):
        """Requirements: FR-OI-0003. SC-OI-0003-1 Wrong signature: refused, 'Invalid signature', no content, no event."""
        raw = self._body()
        response = self._post(raw, signature='0' * 64)
        refusals = self._assert_refused(response, 401, 'invalid_signature')
        self.assertEqual(refusals.provider_code, self.provider.route_key[:64])
        self.assertEqual(refusals.provider_id, self.provider)

    def test_signature_with_other_secret_refused(self):
        """Requirements: FR-OI-0003. A signature made with another secret does not match."""
        response = self._post(self._body(), secret='another-secret')
        self._assert_refused(response, 401, 'invalid_signature')

    def test_missing_signature_refused(self):
        """Requirements: FR-OI-0003. A call without a signature is refused."""
        response = self._post(self._body(), signature='')
        self._assert_refused(response, 401, 'missing_signature')

    def test_missing_timestamp_refused(self):
        """Requirements: FR-OI-0003. A call without a timestamp is refused."""
        response = self._post(self._body(), timestamp=False, signature=self._sign(0, b''))
        refusals = self._refusals()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(len(refusals), 1)
        self.assertFalse(self._events())

    def test_timestamp_six_minutes_old_refused(self):
        """Requirements: FR-OI-0003. SC-OI-0003-1 Old timestamp: 6 minutes old is refused 'Expired timestamp'."""
        response = self._post(self._body(), age=360)
        self._assert_refused(response, 401, 'expired_timestamp')

    def test_timestamp_just_over_limit_refused(self):
        """Requirements: FR-OI-0003. Boundary: 301 seconds old is refused."""
        response = self._post(self._body(), age=301 + 1)
        self._assert_refused(response, 401, 'expired_timestamp')

    def test_timestamp_in_the_future_beyond_limit_refused(self):
        """Requirements: FR-OI-0003. More than 5 minutes ahead of server time is refused as well."""
        response = self._post(self._body(), age=-360)
        self._assert_refused(response, 401, 'expired_timestamp')

    def test_timestamp_four_minutes_old_accepted(self):
        """Requirements: FR-OI-0003. SC-OI-0003-1 Timestamp within limit: 4 minutes old accepted."""
        response = self._post(self._body(), age=240)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(self._events()), 1)

    def test_timestamp_just_under_limit_accepted(self):
        """Requirements: FR-OI-0003. Boundary: 295 seconds old (inside 5 minutes) is accepted."""
        response = self._post(self._body(), age=295)
        self.assertEqual(response.status_code, 202)

    # -- SC-OI-0004-1 ------------------------------------------------------
    def test_switched_off_provider_refused(self):
        """Requirements: FR-OI-0004. SC-OI-0004-1 Switched-off provider: refused and recorded."""
        self.provider.sudo().write({'active': False})
        response = self._post(self._body())
        refusals = self._assert_refused(response, 403, 'switched_off')
        self.assertEqual(refusals.provider_id, self.provider)

    def test_unknown_provider_refused(self):
        """Requirements: FR-OI-0004. SC-OI-0004-1 Unknown provider: refused, recorded with no company."""
        response = self._post(self._body(), route_key='NOPE')
        refusals = self._assert_refused(response, 404, 'unknown_provider')
        self.assertEqual(refusals.provider_code, 'NOPE')
        self.assertFalse(refusals.provider_id)
        self.assertFalse(refusals.company_id)

    def test_content_too_large_refused(self):
        """Requirements: FR-OI-0004. SC-OI-0004-1 Content too large: 1.5 MB refused 'Too large'."""
        raw = self._body(size=int(1.5 * 1024 * 1024))
        response = self._post(raw)
        self._assert_refused(response, 413, 'too_large')

    def test_content_one_byte_over_limit_refused(self):
        """Requirements: FR-OI-0004. Boundary: 1,048,577 bytes is refused."""
        response = self._post(self._body(size=MAX_BODY + 1))
        self._assert_refused(response, 413, 'too_large')

    def test_content_exactly_at_limit_accepted(self):
        """Requirements: FR-OI-0004. Boundary: exactly 1,048,576 bytes is accepted."""
        response = self._post(self._body(size=MAX_BODY))
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(self._events()), 1)

    def test_unreadable_content_refused(self):
        """Requirements: FR-OI-0004. Signed content that is not readable JSON is refused and stores no event."""
        response = self._post(b'not json ' + MARKER.encode())
        self._assert_refused(response, 400, 'unreadable')

    def test_content_without_key_refused(self):
        """Requirements: FR-OI-0002. A signed call without a unique key is refused as unreadable."""
        raw = json.dumps({'kind': 'order', 'ref': 'X', 'data': {'n': MARKER}}).encode()
        response = self._post(raw)
        self._assert_refused(response, 400, 'unreadable')

    # -- SC-OI-0005-1 / BR-OI-0001 ------------------------------------------
    def test_order_received_twice_gives_one_event(self):
        """Requirements: FR-OI-0005, BR-OI-0001. SC-OI-0005-1 Order received twice: second answer already received."""
        raw = self._body()
        first = self._post(raw)
        second = self._post(raw)
        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json(), {'status': 'already_received'})
        self.assertEqual(len(self._events(key='k-55')), 1)
        self.assertEqual(self._events().state, 'received')

    def test_two_events_same_provider_and_key_cannot_both_exist(self):
        """Requirements: BR-OI-0001, FR-OI-0005. SC-OI-0005-1 Two copies at the same moment: the database allows one event."""
        raw = self._body()
        self._post(raw)
        event = self._events()
        vals = {
            'provider_id': self.provider.id, 'kind': 'order', 'unique_key': 'k-55',
            'content_hash': event.content_hash, 'received_date': event.received_date,
            'state': 'received', 'outside_ref': 'MKT-55',
        }
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            with self.env.cr.savepoint():
                self.env['osa3.integration.event'].sudo().create(vals)
                self.env.flush_all()
        self.assertEqual(len(self._events(key='k-55')), 1)

    def test_same_key_at_another_provider_is_new_event(self):
        """Requirements: BR-OI-0001. SC-OI-0006-1 Same key at another provider: applied as a new event."""
        raw = self._body()
        self.assertEqual(self._post(raw).status_code, 202)
        response = self._post(raw, provider=self.shopx)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(self._events(key='k-55')), 1)
        self.assertEqual(len(self._events(provider=self.shopx, key='k-55')), 1)

    # -- SC-OI-0006-1 ------------------------------------------------------
    def test_same_key_other_content_is_conflict(self):
        """Requirements: FR-OI-0006. SC-OI-0006-1 Key reused with other content: first kept, second a conflict, one exception."""
        Exception_ = self.env['osa3.exception'].sudo()
        before = Exception_.search_count([])
        first_raw = self._body(data={'lines': [{'sku': 'Coat', 'qty': 2}]})
        second_raw = self._body(data={'lines': [{'sku': 'Coat', 'qty': 3}]})
        self.assertEqual(self._post(first_raw).status_code, 202)
        response = self._post(second_raw)
        self.assertEqual(response.status_code, 409)
        rows = self._events(key='k-55')
        self.assertEqual(len(rows), 2)
        first = rows.filtered(lambda e: not e.is_conflict)
        second = rows.filtered('is_conflict')
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first.state, 'received')
        self.assertEqual(first.content_hash, hashlib.sha256(first_raw).hexdigest())
        self.assertEqual(first.payload, first_raw.decode())
        self.assertEqual(second.state, 'conflict')
        self.assertEqual(second.conflict_of_id, first)
        self.assertEqual(second.content_hash, hashlib.sha256(second_raw).hexdigest())
        self.assertFalse(first.sale_order_id)
        self.assertFalse(second.sale_order_id)
        self.env.flush_all()
        self.assertEqual(Exception_.search_count([]) - before, 1, 'one exception is raised')
        self.assertTrue((first | second).exception_id, 'the event links its exception')

    # -- BR-OI-0002 --------------------------------------------------------
    def test_events_and_refusals_are_never_deleted(self):
        """Requirements: BR-OI-0002. Unlink raises for an administrator and the superuser alike."""
        self._post(self._body())
        self._post(self._body(key='k-2'), signature='1' * 64)
        event = self._events()
        refusal = self._refusals()
        self.assertTrue(event and refusal)
        for user in (self.env.user, self.env['res.users'].browse(SUPERUSER_ID)):
            for record in (event, refusal):
                with self.assertRaises(REFUSALS), mute_logger('odoo.sql_db', 'odoo.models'):
                    with self.env.cr.savepoint():
                        record.with_user(user).sudo().unlink()
        self.assertTrue(event.exists() and refusal.exists())

    def test_refusals_cannot_be_edited(self):
        """Requirements: BR-OI-0002. The refusal record is append-only, superuser included."""
        self._post(self._body(), signature='1' * 64)
        refusal = self._refusals()
        with self.assertRaises(REFUSALS), mute_logger('odoo.models'):
            with self.env.cr.savepoint():
                refusal.sudo().write({'reason': 'too_large'})

    # -- NFR-OI-0003 -------------------------------------------------------
    def test_secret_and_body_not_logged(self):
        """Requirements: NFR-OI-0003, FR-OI-0002. Log lines of an accepted and a refused call hold neither secret nor body."""
        handler = _Capture()
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            self._post(self._body())
            self._post(self._body(key='k-9'), signature='2' * 64)
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        for line in handler.lines:
            self.assertNotIn(SECRET, line)
            self.assertNotIn(MARKER, line)
        self.assertEqual(len(self._events()), 1)


MARKETPLACE_NOTE = MARKER


@tagged('post_install', '-at_install')
class TestEventAccess(HttpCase):
    """Requirements: FR-OI-0015, NFR-OI-0004, FR-OI-0003. SC-OI-0015-1."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.retail = cls.env['res.company'].create({'name': 'Retail Co'})
        cls.other = cls.env['res.company'].create({'name': 'Other Co'})
        channel = cls.env['osa3.channel'].create(
            {'name': 'Marketplace', 'code': 'MARKETPLACE', 'kind': 'outside',
             'company_id': cls.retail.id})
        wh = cls.env['stock.warehouse'].create(
            {'name': 'Central', 'code': 'WHC', 'company_id': cls.retail.id})
        cls.provider = cls.env['osa3.integration.provider'].sudo().create({
            'code': 'MKT', 'name': 'MKT', 'kind': 'sales_channel', 'company_id': cls.retail.id,
            'channel_id': channel.id, 'warehouse_id': wh.id})
        cls.event = cls.env['osa3.integration.event'].sudo().create({
            'provider_id': cls.provider.id, 'kind': 'order', 'unique_key': 'k-55',
            'content_hash': hashlib.sha256(b'x').hexdigest(), 'payload': 'customer Jane Doe, 1 Main St',
            'outside_ref': 'MKT-55', 'received_date': '2026-11-29 10:00:00',
            'state': 'failed', 'error': 'unknown product', 'error_kind': 'data'})
        cls.unknown_refusal = cls.env['osa3.integration.refusal'].sudo().create({
            'date': '2026-11-29 10:00:00', 'provider_code': 'NOPE', 'reason': 'unknown_provider',
            'remote_addr': '10.0.0.1'})
        cls.own_refusal = cls.env['osa3.integration.refusal'].sudo().create({
            'date': '2026-11-29 10:00:00', 'provider_code': 'MKT', 'provider_id': cls.provider.id,
            'company_id': cls.retail.id, 'reason': 'invalid_signature', 'remote_addr': '10.0.0.2'})
        base_group = cls.env.ref('base.group_user')
        admin_group = None
        for name in ADMIN_GROUP_NAMES:
            admin_group = cls.env.ref(f'{HUB}.{name}', raise_if_not_found=False)
            if admin_group:
                break
        assert admin_group, 'hub administrator group not found'

        def make_user(name, groups, companies):
            return Users.create({
                'name': name, 'login': name.lower(), 'company_id': companies[0].id,
                'company_ids': [(6, 0, [c.id for c in companies])],
                'group_ids': [(6, 0, [base_group.id] + [g.id for g in groups])],
            })

        cls.ada = make_user('Ada', [admin_group], [cls.retail])
        cls.rae = make_user('Rae', [cls.env.ref(f'{HUB}.group_osa3_manager')], [cls.retail])
        cls.bob = make_user('Bob', [cls.env.ref(f'{HUB}.group_osa3_supervisor')], [cls.retail])
        cls.oli = make_user('Oli', [admin_group], [cls.other])
        cls.sysadmin = make_user('Sysadm', [cls.env.ref('base.group_system')],
                                 [cls.retail, cls.other])

    def _as(self, user, company=None):
        return self.env['osa3.integration.event'].with_user(user).with_company(company or self.retail)

    def test_manager_sees_state_and_error_not_content(self):
        """Requirements: FR-OI-0015. SC-OI-0015-1 Manager sees state without content."""
        event = self._as(self.rae).browse(self.event.id)
        data = event.read(['state', 'error', 'outside_ref', 'provider_id'])[0]
        self.assertEqual(data['state'], 'failed')
        self.assertEqual(data['error'], 'unknown product')
        self.assertEqual(data['outside_ref'], 'MKT-55')
        with self.assertRaises(AccessError):
            event.read(['payload'])
        self.assertNotIn('payload', event.fields_get())
        self.assertEqual(len(self._as(self.rae).search([('id', '=', self.event.id)])), 1)

    def test_manager_cannot_change_events(self):
        """Requirements: FR-OI-0015, BR-OI-0002. Users never create, write or delete events."""
        event = self._as(self.rae).browse(self.event.id)
        with self.assertRaises(AccessError):
            event.write({'state': 'applied'})
        with self.assertRaises(AccessError):
            event.unlink()

    def test_hub_administrator_reads_content(self):
        """Requirements: FR-OI-0015. The hub administrator of the provider's company reads the content."""
        event = self._as(self.ada).browse(self.event.id)
        self.assertEqual(event.payload, 'customer Jane Doe, 1 Main St')
        self.assertEqual(event.state, 'failed')

    def test_supervisor_refused(self):
        """Requirements: FR-OI-0015. SC-OI-0015-1 Supervisor opens the link: access refused."""
        event = self._as(self.bob).browse(self.event.id)
        with self.assertRaises(AccessError):
            event.read(['state'])
        with self.assertRaises(AccessError):
            self._as(self.bob).search([('id', '=', self.event.id)])

    def test_administrator_of_other_company_refused(self):
        """Requirements: FR-OI-0015, NFR-OI-0004. SC-OI-0015-1 Administrator of Other Co: direct read and search refused."""
        event = self._as(self.oli, self.other).browse(self.event.id)
        with self.assertRaises(AccessError):
            event.read(['state'])
        with self.assertRaises(AccessError):
            event.read(['payload'])
        self.assertFalse(self._as(self.oli, self.other).search([('id', '=', self.event.id)]))

    def test_refusals_readable_by_administrators_only(self):
        """Requirements: FR-OI-0003, FR-OI-0015, NFR-OI-0004. Only hub administrators read their company's refusals; unknown-provider ones only system administrators."""
        Refusal = self.env['osa3.integration.refusal']
        ada = Refusal.with_user(self.ada).with_company(self.retail)
        self.assertEqual(ada.search([('id', '=', self.own_refusal.id)]), self.own_refusal)
        self.assertFalse(ada.search([('id', '=', self.unknown_refusal.id)]))
        for user in (self.rae, self.bob):
            with self.assertRaises(AccessError):
                Refusal.with_user(user).with_company(self.retail).search([]).read(['reason'])
        sysadmin = Refusal.with_user(self.sysadmin)
        self.assertEqual(
            sysadmin.search([('id', 'in', (self.own_refusal | self.unknown_refusal).ids)]),
            self.own_refusal | self.unknown_refusal)
        oli = Refusal.with_user(self.oli).with_company(self.other)
        self.assertFalse(oli.search([('id', '=', self.own_refusal.id)]))

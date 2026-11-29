"""Acceptance tests of T-001 (skeleton and store fulfillment settings).

Requirements: FR-OSF-0017, NFR-OSF-0005.
Scenarios: SC-OSF-0017-1 (New store defaults, Hold days out of range, Expiry below one hour,
Negative capacity).

The design names no dialog for these settings, only a Fulfillment page on the store form
(UX-OSF-005), so the tests call the model (create/write); the form page itself is left to the
build. The store is the hub's record, reached through the registry so a test fails at run time.
"""
from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

HUB = 'omnichannel_sales_and_pos_management_hub_3'
REFUSALS = (ValidationError, UserError, IntegrityError)


@tagged('post_install', '-at_install')
class TestStoreSettingsAcceptance(TransactionCase):
    """Requirements: FR-OSF-0017, NFR-OSF-0005."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': 'Retail Co'})
        cls.downtown = cls._make_store('Downtown')

    @classmethod
    def _make_store(cls, name, **extra):
        vals = {'name': name, 'company_id': cls.company.id}
        vals.update(extra)
        return cls.env['osa3.store'].create(vals)

    def _refused(self, vals=None, store=None):
        """Save `vals` on a new store (or write on `store`) and expect a refusal."""
        with self.assertRaises(REFUSALS), self.env.cr.savepoint(), mute_logger('odoo.sql_db'):
            if store:
                store.write(vals)
                self.env.flush_all()
            else:
                self._make_store('Refused', **vals)
                self.env.flush_all()

    # -- SC-OSF-0017-1 New store defaults ----------------------------------
    def test_defaults(self):
        """Requirements: FR-OSF-0017. SC-OSF-0017-1 New store defaults: 3, 48, 0, 10."""
        uptown = self._make_store('Uptown')
        self.assertEqual(uptown.pickup_hold_days, 3)
        self.assertEqual(uptown.reservation_expiry_hours, 48)
        self.assertEqual(uptown.daily_capacity, 0)
        self.assertEqual(uptown.routing_priority, 10)

    # -- SC-OSF-0017-1 Hold days out of range ------------------------------
    def test_hold_days_out_of_range(self):
        """Requirements: FR-OSF-0017. SC-OSF-0017-1 Hold days out of range: 0 and 31 refused."""
        for days in (0, 31, -1):
            self._refused({'pickup_hold_days': days}, store=self.downtown)
        self.assertEqual(self.downtown.pickup_hold_days, 3)

    def test_hold_days_out_of_range_on_create(self):
        """Requirements: FR-OSF-0017. SC-OSF-0017-1: a new store with 0 or 31 hold days is refused."""
        self._refused({'pickup_hold_days': 0})
        self._refused({'pickup_hold_days': 31})

    def test_hold_days_boundaries_accepted(self):
        """Requirements: FR-OSF-0017. Boundary rows: 1 and 30 are accepted."""
        self.downtown.write({'pickup_hold_days': 1})
        self.assertEqual(self.downtown.pickup_hold_days, 1)
        self.downtown.write({'pickup_hold_days': 30})
        self.assertEqual(self.downtown.pickup_hold_days, 30)

    # -- SC-OSF-0017-1 Expiry below one hour -------------------------------
    def test_expiry_below_one_hour(self):
        """Requirements: FR-OSF-0017. SC-OSF-0017-1 Expiry below one hour: 0 refused, 1 accepted."""
        self._refused({'reservation_expiry_hours': 0}, store=self.downtown)
        self._refused({'reservation_expiry_hours': -5}, store=self.downtown)
        self._refused({'reservation_expiry_hours': 0})
        self.assertEqual(self.downtown.reservation_expiry_hours, 48)
        self.downtown.write({'reservation_expiry_hours': 1})
        self.assertEqual(self.downtown.reservation_expiry_hours, 1)

    # -- SC-OSF-0017-1 Negative capacity -----------------------------------
    def test_negative_capacity(self):
        """Requirements: FR-OSF-0017. SC-OSF-0017-1 Negative capacity: -1 refused, 0 accepted."""
        self._refused({'daily_capacity': -1}, store=self.downtown)
        self._refused({'daily_capacity': -1})
        self.assertEqual(self.downtown.daily_capacity, 0)
        self.downtown.write({'daily_capacity': 0})
        self.assertEqual(self.downtown.daily_capacity, 0)
        self.downtown.write({'daily_capacity': 25})
        self.assertEqual(self.downtown.daily_capacity, 25)

    def test_routing_priority_saved(self):
        """Requirements: FR-OSF-0017. A routing priority is a whole number the store keeps."""
        self.downtown.write({'routing_priority': 2})
        self.assertEqual(self.downtown.routing_priority, 2)

    def test_refusal_messages_are_plain(self):
        """Requirements: FR-OSF-0017. The refusals carry the plain messages of the task."""
        cases = (
            ({'pickup_hold_days': 0}, 'Hold days must be between 1 and 30'),
            ({'reservation_expiry_hours': 0}, 'Reservation expiry must be at least 1 hour'),
            ({'daily_capacity': -1}, 'Daily capacity cannot be negative'),
        )
        for vals, message in cases:
            with self.assertRaises(ValidationError) as ctx, self.env.cr.savepoint():
                self.downtown.write(vals)
            self.assertIn(message, str(ctx.exception))

    # -- NFR-OSF-0005 -------------------------------------------------------
    def test_installs_without_sibling_apps(self):
        """Requirements: NFR-OSF-0005. The module depends on the shared base and stock_delivery only."""
        module = self.env['ir.module.module'].search([('name', '=', 'osa3_store_fulfillment')])
        self.assertTrue(module, 'module osa3_store_fulfillment is not installed')
        self.assertEqual(set(module.dependencies_id.mapped('name')), {HUB, 'stock_delivery'})

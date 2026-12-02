"""Own tests of the ledger's rules and of the earning screens.

Requirements: BR-SAP-0001, FR-SAP-0040, FR-SAP-0042
The earning list and form are checked from the view definitions each role receives: Odoo's own
`create`, `edit`, `delete` and `export_xlsx` attributes. A button press is not part of these tests: there is none.
"""
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.models.engine.incentive_earning import TRANSITIONS
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.engine import context

from ..common_m2 import M2Common


@tagged('post_install', '-at_install')
class TestLedgerRules(M2Common):
    """Requirements: BR-SAP-0001, FR-SAP-0040, FR-SAP-0042. Screen: UX-SAP-003."""

    def _earning(self):
        self._periods()
        self._plan('cashier', [self._flat(10.0)], milestone='pos_paid', basis='order_amount', budget_amount=1000000.0)
        order = self._pos_order(self.anna, [(self._product('Rule item', 100.0), 1, 0.0)])
        self._process('pos_paid', order, '2026-12-02')
        return self._earnings(self.anna)

    def test_a_client_cannot_send_the_engine_context(self):
        """Requirements: BR-SAP-0001: the key alone is not the engine's proof."""
        earning = self._earning()
        with self.assertRaises(IncentiveRefusal) as caught:
            earning.with_context(**{context.LEDGER_CONTEXT_KEY: True}).write({'amount': 1.0})
        self.assertEqual(caught.exception.code, 'ledger_immutable')

    def test_the_engine_may_write_what_a_user_may_not(self):
        """Requirements: BR-SAP-0001: services.engine alone moves the ledger (later tasks use this for statements)."""
        earning = self._earning()
        context.engine_ledger(earning).write({'state': 'held'})
        self.assertEqual(earning.state, 'held')

    def test_an_earning_never_starts_past_the_lifecycle(self):
        """Requirements: FR-SAP-0042: create cannot skip the moves."""
        earning = self._earning()
        for state in ('approved', 'exported', 'reconciled', 'adjusted', 'reversed'):
            with self.assertRaises(IncentiveRefusal, msg=state):
                earning.copy({'earning_key': 'other:%s' % state, 'state': state})

    def test_a_final_state_never_moves_again(self):
        """Requirements: FR-SAP-0042: through the engine, a final state refuses every further move."""
        earning = self._earning()
        for final in ('reversed', 'reconciled', 'adjusted'):
            self.assertNotIn(final, TRANSITIONS)
            self.env.cr.execute('UPDATE incentive_earning SET state = %s WHERE id = %s', (final, earning.id))
            earning.invalidate_recordset()
            for target in ('earned', 'approved', 'held'):
                with self.assertRaises(IncentiveRefusal, msg='%s -> %s' % (final, target)):
                    context.engine_ledger(earning).write({'state': target})

    def test_the_engine_cannot_rewrite_what_the_earning_stored(self):
        """Requirements: BR-SAP-0001: the engine context moves the state only, never an amount or a base."""
        earning = self._earning()
        for values in ({'amount': 1.0}, {'eligible_base': 1.0}, {'rate': 1.0}, {'conversion_rate': 2.0},
                       {'employee_id': self.ben.id}, {'hold_ids': []}):
            with self.assertRaises(IncentiveRefusal, msg=str(values)) as caught:
                context.engine_ledger(earning).write(values)
            self.assertEqual(caught.exception.code, 'ledger_immutable')
        self.assertEqual(earning.amount, 10.0)

    def test_a_credit_cannot_be_edited(self):
        """Requirements: BR-SAP-0001: the snapshot the earnings were built on stays."""
        credit = self._earning().credit_id
        with self.assertRaises(IncentiveRefusal) as caught:
            context.engine_ledger(credit).write({'share_percent': 50.0})
        self.assertEqual(caught.exception.code, 'ledger_immutable')

    def test_earnings_and_credits_cannot_be_deleted(self):
        """Requirements: BR-SAP-0001."""
        earning = self._earning()
        with self.assertRaises(IncentiveRefusal):
            earning.credit_id.unlink()
        with self.assertRaises(IncentiveRefusal):
            earning.unlink()

    def test_earning_sits_in_the_period_of_its_event(self):
        """Requirements: BR-SAP-0006: the period comes from the placement of the event date."""
        earning = self._earning()
        self.assertEqual((earning.period_id.date_from.month, earning.company_id), (12, self.company))

    def test_a_cashier_reads_their_own_earnings_and_changes_nothing(self):
        """Requirements: BR-SAP-0001: the ledger grants no user a write."""
        earning = self._earning()
        own = earning.with_user(self.cashier_user)
        self.assertEqual(own.search([]), earning)
        self.assertEqual(own.amount, 10.0)
        with self.assertRaises(AccessError):
            own.write({'state': 'held'})
        with self.assertRaises(AccessError):
            own.create({'earning_key': 'x'})
        self.assertFalse(earning.with_user(self.rep_user).search([]))

    def test_list_and_form_offer_no_create_edit_or_delete(self):
        """Requirements: BR-SAP-0001: UX-SAP-003 refusal path and native actions."""
        for view_type in ('list', 'form'):
            arch = etree.fromstring(self.env['incentive.earning'].with_user(self.adm).get_view(view_type=view_type)['arch'])
            self.assertEqual((arch.get('create'), arch.get('edit'), arch.get('delete')), ('0', '0', '0'), view_type)

    def test_only_administrators_reviewers_and_detail_viewers_may_export(self):
        """Requirements: UX-SAP-003 native actions: Odoo offers Export only to its export group."""
        earning = self._earning()
        for user in (self.cashier_user, self.mgr, self.sup):
            self.assertFalse(user.has_group('base.group_allow_export'), user.login)
        for user in (self.adm, self.reviewer):
            self.assertTrue(user.has_group('base.group_allow_export'), user.login)
        with self.assertRaises(UserError):
            earning.with_user(self.cashier_user).export_data(['amount'])
        self.assertEqual(earning.with_user(self.adm).export_data(['amount'])['datas'], [[10.0]])

    def test_another_holder_of_the_export_right_is_refused(self):
        """Requirements: UX-SAP-003 native actions: Odoo's global export right alone does not open the ledger."""
        earning = self._earning()
        self.sup.group_ids = [Command.link(self.env.ref('base.group_allow_export').id)]
        with self.assertRaises(AccessError):
            earning.with_user(self.sup).export_data(['amount'])

    def test_empty_list_says_what_creates_earnings(self):
        """Requirements: UX-SAP-003 empty path."""
        action = self.env.ref('sales_and_pos_commission_first_end_to_end_slice.incentive_earning_action')
        self.assertIn('milestone', action.help)

    def test_search_filters_by_period_and_state(self):
        """Requirements: UX-SAP-003 happy path."""
        arch = etree.fromstring(self.env['incentive.earning'].get_view(view_type='search')['arch'])
        names = {node.get('name') for node in arch.iter('filter')}
        self.assertTrue({'pending', 'earned', 'group_period', 'group_state'} <= names)

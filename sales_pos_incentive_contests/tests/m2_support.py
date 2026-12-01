"""Shared fixtures of the milestone M2 acceptance tests (not a test file).

Main-app records (plan, version, source event, credit, earning, hold) are made through the
registry with the field names of the main app's data model, as the earlier answers agreed:
the fixtures are re-checked when the main app lands.
Services of this module are reached by name at run time, never imported at module load, so a
missing service fails the test and not the import.
"""
import importlib
import itertools
from datetime import date

from odoo import Command
from odoo.tests.common import TransactionCase

MAIN = 'sales_and_pos_commission_first_end_to_end_slice'
THIS = 'sales_pos_incentive_contests'
_SEQ = itertools.count(1)


def service(name):
    """Import ``services/<name>.py`` of the module at run time."""
    return importlib.import_module('odoo.addons.%s.services.%s' % (THIS, name))


def group(env, name):
    return env.ref('%s.group_incentive_%s' % (MAIN, name))


class M2Case(TransactionCase):
    """Two stores, a team, employees with a work contact and the users of the roles."""

    @classmethod
    def _employee(cls, name, **vals):
        return cls.env['hr.employee'].create(dict(
            vals, name=name, work_email='%s@example.com' % name.lower().replace(' ', '.')))

    @classmethod
    def _user(cls, login, groups, employee=None, stores=None):
        env = cls.env
        vals = {
            'name': login, 'login': login, 'email': login + '@example.com',
            'company_id': env.company.id, 'company_ids': [Command.set(env.company.ids)],
            'group_ids': [Command.set(
                [env.ref('base.group_user').id] + [group(env, g).id for g in groups])],
        }
        if employee:
            vals['incentive_employee_id'] = employee.id
        if stores:
            vals['incentive_pos_config_ids'] = [Command.set(stores.ids)]
        return env['res.users'].with_context(no_reset_password=True).create(vals)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        cls.downtown = env['pos.config'].create({'name': 'Downtown'})
        cls.airport = env['pos.config'].create({'name': 'Airport'})
        cls.team = env['crm.team'].create({'name': 'Downtown team'})
        cls.anna = cls._employee('Anna')
        cls.tom = cls._employee('Tom')
        cls.dana = cls._employee('Dana')
        cls.lea = cls._employee('Lea')
        cls.ben = cls._employee('Ben')
        cls.eva_emp = cls._employee('Eva')
        cls.u_eva = cls._user('m2_eva', ['sales_manager', 'reviewer'], cls.eva_emp)
        cls.u_carla = cls._user('m2_carla', ['reviewer'])
        cls.u_ada = cls._user('m2_ada', ['admin'])
        cls.u_sam = cls._user('m2_sam', ['supervisor'], None, cls.downtown)
        cls.u_rep = cls._user('m2_rep', ['sales_rep'])
        cls.team.user_id = cls.u_eva
        cls.graph = {}

    # ----- contests ---------------------------------------------------------

    def make_contest(self, **vals):
        base = {
            'name': 'Phone week', 'kind': 'ranking', 'state': 'running',
            'date_start': date(2026, 12, 7), 'date_end': date(2026, 12, 13),
            'measure': 'units', 'tie_break': 'earliest', 'visibility': 'store',
            'company_id': self.company.id, 'owner_id': self.u_eva.id,
        }
        base.update(vals)
        return self.env['incentive.contest'].create(base)

    def refresh(self, contest):
        stats = service('leaderboard').refresh(contest)
        self.env.flush_all()
        contest.invalidate_recordset()
        contest.participant_ids.invalidate_recordset()
        return stats

    def row(self, contest, employee):
        return self.env['incentive.contest.participant'].search([
            ('contest_id', '=', contest.id), ('employee_id', '=', employee.id)])

    # ----- main-app records -------------------------------------------------

    def _new(self, model, **vals):
        return self.env[model].sudo().create(dict(vals, company_id=self.company.id))

    def _version(self, currency=None):
        currency = currency or self.company.currency_id
        if currency.id not in self.graph:
            plan = self._new('incentive.plan', name='Plan %d' % next(_SEQ), owner_id=self.env.user.id,
                             currency_id=currency.id, channel='both')
            version = self._new('incentive.plan.version', plan_id=plan.id, number=1, state='active',
                                date_start=date(2026, 1, 1), author_id=self.env.user.id,
                                milestone='so_confirmed', basis='order_amount')
            self.graph[currency.id] = (plan, version)
        return self.graph[currency.id]

    def sale_line(self, partner=None, qty=1.0, product=None):
        """A confirmed-looking sales order line; credits point at it."""
        partner = partner or self.env['res.partner'].create({'name': 'Customer %d' % next(_SEQ)})
        product = product or self.env['product.product'].create({'name': 'Phone %d' % next(_SEQ)})
        order = self.env['sale.order'].sudo().create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': qty})],
        })
        return order.order_line

    def credit(self, employee, quantity=1.0, net=100.0, margin=50.0, day=date(2026, 12, 8),
               line=None, store=None, team=None, product=None, currency=None, share=100.0,
               new_customer=False, version=None, partner=None, pos_line=None, **extra):
        """One credit of ``employee`` on a (new or given) sale line; returns the credit."""
        currency = currency or self.company.currency_id
        plan, own_version = self._version(currency)
        key = next(_SEQ)
        if pos_line:
            source = {'pos_order_id': pos_line.order_id.id, 'pos_line_id': pos_line.id}
            event_vals = {'event_type': 'pos_paid', 'pos_order_id': pos_line.order_id.id}
            product = pos_line.product_id
        else:
            line = line or self.sale_line(partner=partner, qty=abs(quantity) or 1.0, product=product)
            source = {'sale_order_id': line.order_id.id, 'sale_line_id': line.id}
            event_vals = {'event_type': 'so_confirmed', 'sale_order_id': line.order_id.id}
            product = line.product_id
        event = self._new('incentive.source.event', event_key='m2-ev-%d' % key, event_date=day,
                          state='done', **event_vals)
        vals = dict(
            source, credit_key='m2-cr-%d' % key, event_id=event.id, version_id=(version or own_version).id,
            employee_id=employee.id, share_percent=share, pos_config_id=store.id if store else False,
            team_id=team.id if team else False, product_id=product.id, date=day,
            net_amount=net, margin_amount=margin, quantity=quantity, currency_id=currency.id,
            is_new_customer=new_customer)
        vals.update(extra)
        return self._new('incentive.credit', **vals)

    def second_plan_version(self, currency=None):
        """A version of another plan, for a line credited under two plans."""
        currency = currency or self.company.currency_id
        plan = self._new('incentive.plan', name='Plan %d' % next(_SEQ), owner_id=self.env.user.id,
                         currency_id=currency.id, channel='both')
        return self._new('incentive.plan.version', plan_id=plan.id, number=1, state='active',
                         date_start=date(2026, 1, 1), author_id=self.env.user.id,
                         milestone='so_confirmed', basis='order_amount')

    def notices(self, employee):
        """Number of messages sent to the work contact of ``employee``."""
        partner = employee.work_contact_id
        return self.env['mail.message'].sudo().search_count([('partner_ids', 'in', partner.ids)])

    def pos_line(self, qty=1.0, partner=None, refunds=None, price=25.0):
        """A POS order line (made without a session flow); ``refunds`` is the line it refunds."""
        partner = partner or self.env['res.partner'].create({'name': 'Customer %d' % next(_SEQ)})
        session = self.env['pos.session'].create({'config_id': self.downtown.id})
        product = refunds.product_id if refunds else self.env['product.product'].create(
            {'name': 'POS phone %d' % next(_SEQ)})
        line = {'product_id': product.id, 'name': product.name, 'qty': qty, 'price_unit': price,
                'price_subtotal': qty * price, 'price_subtotal_incl': qty * price}
        if refunds:
            line['refunded_orderline_id'] = refunds.id
        order = self.env['pos.order'].create({
            'session_id': session.id, 'company_id': self.company.id, 'partner_id': partner.id,
            'amount_tax': 0.0, 'amount_total': qty * price, 'amount_paid': 0.0, 'amount_return': 0.0,
            'lines': [Command.create(line)]})
        return order.lines

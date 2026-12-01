"""Shared fixtures of the M2 engine acceptance tests (EMPTY-35 .. EMPTY-39).

Not a test module: it holds a POS + accounting base, employees with users, periods, a plan
builder that activates a version, native POS order and sales order builders, and the two engine
entry points the design publishes (``engine.ingest.record_event`` and ``engine.run.process_pending``).
Service modules are imported when a test runs, never at import time, so a missing service is a red
test and not an import error.
"""
import importlib
from calendar import monthrange
from datetime import date

from freezegun import freeze_time

from odoo import Command, SUPERUSER_ID
from odoo.addons.point_of_sale.tests.common import CommonPosTest

M = 'sales_and_pos_commission_first_end_to_end_slice'


def service(name):
    """Import ``services.<name>`` of the module at call time."""
    return importlib.import_module('odoo.addons.%s.services.%s' % (M, name))


class EngineCommon(CommonPosTest):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.env = cls.env(user=SUPERUSER_ID, context=dict(cls.env.context, allowed_company_ids=[company.id]))
        env = cls.env
        cls.company = company
        cls.currency = cls.company.currency_id
        cls.config = cls.pos_config_usd
        cls.tax21 = env['account.tax'].create({'name': 'Incentive VAT 21', 'amount': 21})
        cls.staff_tag = env['res.partner.category'].create({'name': 'Incentive Staff'})
        cls.customer = env['res.partner'].create({'name': 'Incentive Customer'})
        cls.customer2 = env['res.partner'].create({'name': 'Incentive Customer Two'})
        cls.anna = cls._employee('Anna Cashier')
        cls.ben = cls._employee('Ben Rep')
        cls.eva = cls._employee('Eva Manager')
        cls.adm = cls._user('inc_adm', 'admin')
        cls.reviewer = cls._user('inc_rev', 'reviewer')
        cls.sup = cls._user('inc_sup', 'supervisor')
        cls.sup_other = cls._user('inc_sup2', 'supervisor')
        cls.mgr = cls._user('inc_mgr', 'sales_manager')
        cls.mgr_other = cls._user('inc_mgr2', 'sales_manager')
        cls.cashier_user = cls._user('inc_cash', 'cashier')
        cls.rep_user = cls._user('inc_rep', 'sales_rep')
        cls.rep2_user = cls._user('inc_rep2', 'sales_rep')
        cls._link(cls.rep_user, cls.ben)
        cls._link(cls.cashier_user, cls.anna)
        cls._link(cls.mgr, cls.eva)
        cls.rep2_emp = cls._employee('Rita Rep')
        cls._link(cls.rep2_user, cls.rep2_emp)
        cls.mgr_other_emp = cls._employee('Other Manager')
        cls._link(cls.mgr_other, cls.mgr_other_emp)
        cls.sup.incentive_pos_config_ids = [Command.set(cls.config.ids)]
        cls.sup_other.incentive_pos_config_ids = [Command.set(cls.pos_config_eur.ids)]

    # ---- people -------------------------------------------------------------------------
    @classmethod
    def _employee(cls, name, parent=None):
        return cls.env['hr.employee'].create({
            'name': name, 'parent_id': parent.id if parent else False, 'company_id': cls.company.id})

    @classmethod
    def _user(cls, login, group):
        env = cls.env
        return env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'company_ids': [Command.set(cls.company.ids)], 'company_id': cls.company.id,
            'group_ids': [Command.set([env.ref('base.group_user').id,
                                       env.ref('%s.group_incentive_%s' % (M, group)).id])]})

    @classmethod
    def _link(cls, user, employee):
        user.incentive_employee_id = employee
        employee.user_id = user

    # ---- periods ------------------------------------------------------------------------
    def _period(self, year, month):
        """The company's period of that month (created when missing), open."""
        first = date(year, month, 1)
        found = self.env['incentive.period'].search([
            ('company_id', '=', self.company.id), ('date_from', '=', first)], limit=1)
        return found or self.env['incentive.period'].create({
            'name': '%04d-%02d' % (year, month), 'company_id': self.company.id,
            'date_from': first, 'date_to': date(year, month, monthrange(year, month)[1])})

    def _periods(self, start=(2026, 1), end=(2027, 3)):
        year, month = start
        while (year, month) <= end:
            self._period(year, month)
            month += 1
            if month == 13:
                year, month = year + 1, 1

    def _set_period_state(self, period, state):
        """Move a period without the lifecycle: freeze and lock belong to later tasks."""
        self.env.cr.execute('UPDATE incentive_period SET state = %s WHERE id = %s', (state, period.id))
        period.invalidate_recordset()

    # ---- plans --------------------------------------------------------------------------
    def _plan(self, kind='cashier', rules=(), activate_on='2026-01-01', name=None, **terms):
        """Create a plan from its template, set the version's terms and rules, approve and activate it.

        ``rules`` is a list of incentive.rule value dicts; ``terms`` are written on the version.
        Returns the active version.
        """
        env = self.env
        plan = env['incentive.plan'].create({
            'name': name or 'Plan %s' % kind, 'company_id': self.company.id,
            'owner_id': self.adm.id, 'template_kind': kind,
            'currency_id': self.currency.id})
        version = plan.version_ids.sorted('number')[:1]
        version.rule_ids.unlink()
        values = {'date_start': date(2026, 1, 1), 'recovery_method': 'carry_forward'}
        values.update(terms)
        version.write(values)
        for index, rule in enumerate(rules):
            env['incentive.rule'].create(dict({'version_id': version.id, 'priority': 10 + index}, **rule))
        version.with_user(self.adm).action_submit_testing()
        version.with_user(self.reviewer).action_approve()
        with freeze_time(activate_on):
            version.with_user(self.adm).action_schedule()
            version.with_user(self.adm)._cron_activate()
        assert version.state == 'active', version.state
        return version

    @staticmethod
    def _flat(rate, **extra):
        return dict({'name': 'Flat %s' % rate, 'rule_type': 'flat', 'amount_mode': 'percent',
                     'rate_percent': rate}, **extra)

    # ---- native documents ---------------------------------------------------------------
    def _product(self, name, price, cost=0.0, tax=None):
        template = self.env['product.template'].create({
            'name': name, 'available_in_pos': True, 'list_price': price, 'standard_price': cost,
            'taxes_id': [Command.set(tax.ids if tax else [])], 'type': 'consu', 'is_storable': False,
            'sale_ok': True})
        template.taxes_id = [Command.set(tax.ids if tax else [])]   # the company default tax is added on create
        return template.product_variant_id

    def _pos_order(self, employee, lines, day='2026-12-02', partner=None, config=None, refund=False):
        """A paid POS order of the cashier; ``lines`` = [(product, qty, discount_percent)]."""
        config = config or self.config
        data = {
            'pos_config': config,
            'order_data': {'employee_id': employee.id, 'date_order': '%s 10:00:00' % day,
                           'partner_id': partner.id if partner else False},
            'line_data': [{'product_id': p.id, 'qty': q, 'discount': d} for p, q, d in lines],
            'payment_data': [{'payment_method_id': self.bank_payment_method.id}],
        }
        if refund:
            data['refund_data'] = [{'payment_method_id': self.bank_payment_method.id}]
        order, refund_order = self.create_backend_pos_order(data)
        order.date_order = '%s 10:00:00' % day     # paying an order stamps the clock: put the sale date back
        return order

    def _sale_order(self, user, lines, partner=None, day='2026-12-02', confirm=False):
        """A sales order of the salesperson; ``lines`` = [(product, qty, price, discount, cost)]."""
        env = self.env
        order = env['sale.order'].with_user(SUPERUSER_ID).create({
            'partner_id': (partner or self.customer).id, 'user_id': user.id,
            'date_order': '%s 09:00:00' % day,
            'order_line': [Command.create({
                'product_id': p.id, 'product_uom_qty': q, 'price_unit': price, 'discount': disc,
                'purchase_price': cost}) for p, q, price, disc, cost in lines]})
        if confirm:
            order.action_confirm()
        return order

    # ---- engine -------------------------------------------------------------------------
    def _ingest(self, event_type, record, day):
        service('engine.ingest').record_event(self.env, event_type, record, date.fromisoformat(day))

    def _run(self):
        """Process the pending events of the company, as the cron does."""
        return service('engine.run').process_pending(self.env, self.company)

    def _process(self, event_type, record, day):
        self._ingest(event_type, record, day)
        self._run()

    def _earnings(self, employee, **filters):
        domain = [('employee_id', '=', employee.id)] + [(k, '=', v) for k, v in filters.items()]
        return self.env['incentive.earning'].search(domain, order='id')

    # ---- targets ------------------------------------------------------------------------
    def _target(self, employee, plan, amount, date_from, date_to, **extra):
        """A published employee target with one assignment for the employee."""
        target = self.env['incentive.target'].create(dict({
            'name': 'Target %s' % employee.name, 'company_id': self.company.id, 'plan_id': plan.plan_id.id,
            'level': 'employee', 'employee_id': employee.id, 'measure': 'amount',
            'period_type': 'month', 'date_from': date_from, 'date_to': date_to,
            'target_amount': amount, 'currency_id': self.currency.id}, **extra))
        target.action_publish()
        assignment = target.assignment_ids.filtered(lambda a: a.employee_id == employee)[:1]
        if not assignment:
            assignment = self.env['incentive.target.assignment'].create({
                'target_id': target.id, 'assignee_type': 'employee', 'employee_id': employee.id,
                'date_from': date_from, 'date_to': date_to})
        return target, assignment

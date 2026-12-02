"""Shared fixtures of the M2 acceptance tests of EMPTY-27 .. EMPTY-34.

Not a test module. It extends the engine fixtures (``common_engine``) with a plan version that stops
in testing (the safety and approval checks need that), rule and condition builders, a locked period
helper and a few readers that tolerate a row given as a dict or as a record.
"""
from datetime import date

from odoo import Command

from .common_engine import EngineCommon, M, service  # noqa: F401  (re-exported for the test files)


def get(row, key):
    """Read ``key`` of a service row that may be a dict, a record or a plain object."""
    if isinstance(row, dict):
        return row[key]
    return getattr(row, key)


def rid(value):
    """The id of a many2one value or of an integer reference."""
    return getattr(value, 'id', value)


class M2Common(EngineCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The simulator reads the picked orders as the logged-in user (no sudo), so the incentive
        # administrator needs the sales and POS user rights to read sale.order and pos.order.
        cls.adm.write({'group_ids': [
            Command.link(cls.env.ref('sales_team.group_sale_salesman').id),
            Command.link(cls.env.ref('point_of_sale.group_pos_user').id)]})
        cls.ben.parent_id = cls.eva
        cls.anna.parent_id = cls.eva
        cls.rep2_emp.parent_id = cls.eva
        cls.phones = cls.env['product.category'].create({'name': 'Phones'})
        cls.tablets = cls.env['product.category'].create({'name': 'Tablets'})

    # ---- plan versions that stop before approval -----------------------------------------
    def _testing_version(self, rules=(), kind='cashier', **terms):
        """A plan version in testing (not approved): its rules are incentive.rule value dicts.

        A rule dict may carry ``conditions``: a list of incentive.rule.condition value dicts.
        """
        env = self.env
        plan = env['incentive.plan'].create({
            'name': 'Plan %s' % kind, 'company_id': self.company.id, 'owner_id': self.adm.id,
            'template_kind': kind, 'currency_id': self.currency.id})
        version = plan.version_ids.sorted('number')[:1]
        version.rule_ids.unlink()
        values = {'date_start': date(2026, 1, 1), 'recovery_method': 'carry_forward',
                  'milestone': 'pos_paid', 'basis': 'order_amount'}
        values.update(terms)
        version.write(values)
        for index, rule in enumerate(rules):
            rule = dict(rule)
            conditions = rule.pop('conditions', ())
            record = env['incentive.rule'].create(dict({'version_id': version.id, 'priority': 10 + index}, **rule))
            for condition in conditions:
                env['incentive.rule.condition'].create(dict({'rule_id': record.id}, **condition))
        version.with_user(self.adm).action_submit_testing()
        return version

    def _category_condition(self, category):
        return {'node_type': 'leaf', 'dimension': 'category', 'operator': 'in',
                'product_categ_ids': [Command.set(category.ids)]}

    def _channel_condition(self, channel):
        return {'node_type': 'leaf', 'dimension': 'channel', 'operator': 'eq', 'value_key': channel}

    def _approve(self, version):
        """The reviewer approves a version in testing."""
        version.with_user(self.reviewer).action_approve()

    # ---- periods -----------------------------------------------------------------------------
    def _lock(self, period):
        self._set_period_state(period, 'locked')

    # ---- native documents ----------------------------------------------------------------------
    def _paid_pos_order_no_employee(self, day='2026-12-02', price=100.0):
        product = self._product('Gap item %s' % price, price)
        return self._pos_order(self.env['hr.employee'], [(product, 1, 0.0)], day=day)

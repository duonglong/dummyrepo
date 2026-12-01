from collections import namedtuple

from odoo import Command, fields
from odoo.tests.common import TransactionCase

MAIN_APP = 'sales_and_pos_commission_first_end_to_end_slice'
GROUP_NAMES = {
    'CSH': 'cashier', 'REP': 'sales_representative', 'SUP': 'store_supervisor',
    'MGR': 'sales_manager', 'ADM': 'admin', 'FIN': 'reviewer',
    'EXE': 'executive_viewer', 'DET': 'detail_viewer', 'PRT': 'portal_staff',
}
ReplayResult = namedtuple('ReplayResult', 'per_employee total line_count')


def replay(env, version, credits, terms=None):
    """Stand-in for the main app's history replay (test use only).

    Returns the net amounts of the credits per employee, so a test of the simulation
    has a known result until the main app publishes the real replay.
    """
    per_employee = {}
    for credit in credits:
        per_employee[credit.employee_id.id] = per_employee.get(credit.employee_id.id, 0.0) + credit.net_amount
    return ReplayResult(per_employee, sum(per_employee.values()), len(credits))


class AnalyticsCase(TransactionCase):
    """Two companies, a EUR/USD rate set and one user per main-app group.

    Where the main app has not defined a group yet, a group of the expected
    external id is created for the test and rolled back with it.
    """

    replay = staticmethod(replay)

    @classmethod
    def _group(cls, code):
        xml_id = '%s.group_incentive_%s' % (MAIN_APP, GROUP_NAMES[code])
        group = cls.env.ref(xml_id, raise_if_not_found=False)
        if not group:
            name = xml_id.split('.')[1]
            group = cls.env['res.groups'].create({'name': name})
            cls.env['ir.model.data'].create({
                'module': MAIN_APP, 'name': name, 'model': 'res.groups', 'res_id': group.id,
            })
        return group

    @classmethod
    def _make_user(cls, code):
        login = 'ana_%s' % code.lower()
        # the native export right is given to all, so only the guard under test decides
        group_ids = [
            cls.env.ref('base.group_user').id, cls.env.ref('base.group_allow_export').id, cls._group(code).id]
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'email': login + '@example.com',
            'group_ids': [Command.set(group_ids)],
        })

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.eur = env.ref('base.EUR')
        cls.usd = env.ref('base.USD')
        cls.eur.active = cls.usd.active = True
        cls.company_eu = env['res.company'].create({'name': 'Analytics EU', 'currency_id': cls.eur.id})
        cls.company_us = env['res.company'].create({'name': 'Analytics US', 'currency_id': cls.usd.id})
        # Odoo stores a rate as units of the currency per unit of the company currency
        for company, currency, day, rate in (
            (cls.company_eu, cls.eur, '2026-01-01', 1.0),
            (cls.company_eu, cls.usd, '2026-01-01', 0.8),
            (cls.company_eu, cls.usd, '2026-12-01', 0.92),
            (cls.company_us, cls.usd, '2026-01-01', 1.0),
        ):
            env['res.currency.rate'].create({
                'currency_id': currency.id, 'company_id': company.id,
                'name': fields.Date.to_date(day), 'rate': rate,
            })
        cls.users = {code: cls._make_user(code) for code in GROUP_NAMES}

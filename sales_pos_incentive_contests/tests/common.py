from datetime import date

from odoo.tests.common import TransactionCase


class ContestCase(TransactionCase):
    """Shared set-up of the contest tests: two companies, a store, a team and three employees."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': 'Contest test company B'})
        cls.store = cls.env['pos.config'].create({'name': 'Downtown'})
        cls.team = cls.env['crm.team'].create({'name': 'Downtown team'})
        cls.anna = cls.env['hr.employee'].create({'name': 'Anna'})
        cls.tom = cls.env['hr.employee'].create({'name': 'Tom'})
        cls.dana = cls.env['hr.employee'].create({'name': 'Dana'})

    def make_contest(self, **vals):
        base = {
            'name': 'Phone week',
            'kind': 'ranking',
            'date_start': date(2026, 12, 7),
            'date_end': date(2026, 12, 13),
            'measure': 'units',
            'tie_break': 'earliest',
            'visibility': 'store',
        }
        base.update(vals)
        return self.env['incentive.contest'].create(base)

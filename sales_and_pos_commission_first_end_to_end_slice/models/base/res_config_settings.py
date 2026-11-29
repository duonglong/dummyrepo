from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    incentive_accrual_journal_id = fields.Many2one(related='company_id.incentive_accrual_journal_id', readonly=False)
    incentive_expense_account_id = fields.Many2one(related='company_id.incentive_expense_account_id', readonly=False)
    incentive_liability_account_id = fields.Many2one(related='company_id.incentive_liability_account_id', readonly=False)
    incentive_accrual_enabled = fields.Boolean(related='company_id.incentive_accrual_enabled', readonly=False)
    incentive_dispute_window_days = fields.Integer(related='company_id.incentive_dispute_window_days', readonly=False)
    incentive_payroll_code = fields.Char(related='company_id.incentive_payroll_code', readonly=False)

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    incentive_accrual_journal_id = fields.Many2one(
        'account.journal', string='Accrual Journal', ondelete='restrict', check_company=True,
        help="Journal that receives the monthly accrual entries for incentive money owed to staff.")
    incentive_expense_account_id = fields.Many2one(
        'account.account', string='Incentive Expense Account', ondelete='restrict', check_company=True,
        help="Account debited when incentives are accrued.")
    incentive_liability_account_id = fields.Many2one(
        'account.account', string='Incentive Liability Account', ondelete='restrict', check_company=True,
        help="Account credited when incentives are accrued.")
    incentive_accrual_enabled = fields.Boolean(
        string='Post Accruals',
        help="Off by default. It can be turned on only when the journal and both accounts are set.")
    incentive_dispute_window_days = fields.Integer(
        string='Dispute Window (days)', default=14,
        help="Days after a statement is published during which staff may dispute a line. 0 means no window.")
    incentive_payroll_code = fields.Char(
        string='Default Payroll Code', default='INCENTIVE',
        help="Payroll earning code used when no mapping applies, for example INCENTIVE.")

    @api.constrains('incentive_accrual_enabled', 'incentive_accrual_journal_id',
                    'incentive_expense_account_id', 'incentive_liability_account_id')
    def _check_incentive_accrual_accounts(self):
        """Refuse switching accrual posting on while the journal or an account is missing.

        Requirements: BR-SAP-0009
        """
        for company in self.filtered('incentive_accrual_enabled'):
            if not (company.incentive_accrual_journal_id and company.incentive_expense_account_id
                    and company.incentive_liability_account_id):
                raise ValidationError(self.env._(
                    "Set the accrual journal, the expense account and the liability account before turning on accrual posting."))

import calendar

from odoo import fields, models
from odoo.exceptions import UserError

from .incentive_target import LEVEL_FIELD

# the target levels a template line can create: the others need a reference a template cannot carry
TEMPLATE_LEVELS = [('company', 'Company'), ('region', 'Region'), ('store', 'Store'), ('pos_config', 'Till'),
                   ('team', 'Team'), ('employee', 'Employee')]


class IncentiveTargetTemplateLine(models.Model):
    """One level, measure and value of a template.

    Requirements: FR-SAP-0003
    """
    _name = 'incentive.target.template.line'
    _description = 'Incentive Target Template Line'
    _order = 'template_id, id'
    _check_company_auto = True

    template_id = fields.Many2one(
        'incentive.target.template', required=True, ondelete='cascade', index=True, check_company=True)
    company_id = fields.Many2one(related='template_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='template_id.currency_id')
    level = fields.Selection(TEMPLATE_LEVELS, required=True, default='employee', help="What each target is set for.")
    measure = fields.Selection(
        [('amount', 'Amount'), ('quantity', 'Quantity'), ('margin', 'Margin'),
         ('new_customers', 'New customers'), ('upt', 'Units per transaction'),
         ('aov', 'Average order value'), ('attachment', 'Attachment rate'), ('collected', 'Collected amount')],
        required=True, default='amount', help="What is counted towards the target.")
    value = fields.Monetary(currency_field='currency_id', required=True)
    role = fields.Many2one(
        'hr.job', string='Role', check_company=True,
        help="Only the employees with this job position get a target. Empty: every employee given.")

    def _target_values(self, date_from, date_to, pos_config, employees, region, team):
        """The values of the draft targets of this line for the period.

        Requirements: FR-SAP-0003
        """
        self.ensure_one()
        template = self.template_id
        base = {
            'company_id': template.company_id.id, 'level': self.level, 'measure': self.measure,
            'period_type': _period_type(date_from, date_to), 'date_from': date_from, 'date_to': date_to,
            'target_amount': self.value, 'currency_id': template.currency_id.id,
            'pos_config_id': pos_config.id if pos_config else False,
        }
        if self.level == 'employee':
            staff = (employees or self.env['hr.employee']).filtered(
                lambda employee: not self.role or employee.job_id == self.role)
            return [dict(base, employee_id=employee.id, name="%s – %s" % (template.name, employee.name))
                    for employee in staff]
        reference = {'region': region, 'team': team, 'store': pos_config, 'pos_config': pos_config}.get(self.level)
        if self.level != 'company' and not reference:
            raise UserError(self.env._(
                "Choose the %s to apply the template to.", dict(self._fields['level'].selection)[self.level].lower()))
        values = dict(base, name=template.name)
        if self.level in LEVEL_FIELD:
            values[LEVEL_FIELD[self.level]] = reference.id
        return [values]


def _period_type(date_from, date_to) -> str:
    """'month' for a whole calendar month, 'day' for one day, else 'campaign'."""
    if date_from == date_to:
        return 'day'
    last_day = calendar.monthrange(date_from.year, date_from.month)[1]
    if date_from.day == 1 and date_to == date_from.replace(day=last_day):
        return 'month'
    return 'campaign'

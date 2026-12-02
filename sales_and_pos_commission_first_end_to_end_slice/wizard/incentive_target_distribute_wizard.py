from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.target import distribute as distribute_service


class IncentiveTargetDistributeWizard(models.TransientModel):
    """The dialog of the Distribute button: split a parent target over employees.

    Requirements: FR-SAP-0002
    """
    _name = 'incentive.target.distribute.wizard'
    _description = 'Distribute Target'
    _check_company_auto = True

    target_id = fields.Many2one('incentive.target', string='Parent Target', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='target_id.company_id')
    currency_id = fields.Many2one(related='target_id.currency_id')
    parent_value = fields.Monetary(related='target_id.target_amount', currency_field='currency_id')
    method = fields.Selection(
        [('equal', 'Equal'), ('weighted', 'Weighted'), ('historical', 'Historical'), ('manual', 'Manual')],
        required=True, default='equal',
        help="Historical follows each employee's share of the actuals of the previous period of the same length.")
    line_ids = fields.One2many(
        'incentive.target.distribute.line', 'wizard_id', string='Employees', check_company=True)
    difference = fields.Monetary(
        compute='_compute_difference', currency_field='currency_id',
        help="The parent value minus the manual values: zero when the split is complete.")

    @api.depends('method', 'parent_value', 'line_ids.value')
    def _compute_difference(self):
        for wizard in self:
            wizard.difference = (
                wizard.currency_id.round(wizard.parent_value - sum(wizard.line_ids.mapped('value')))
                if wizard.method == 'manual' else 0.0)

    def action_distribute(self):
        """Create the draft child targets in this transaction and open them.

        Requirements: FR-SAP-0002
        """
        self.ensure_one()
        children = distribute_service.distribute(self.target_id, self.method, self.line_ids)
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Child Targets"), 'res_model': 'incentive.target',
            'view_mode': 'list,form', 'domain': [('id', 'in', children.ids)], 'target': 'current',
        }


class IncentiveTargetDistributeLine(models.TransientModel):
    """One employee of the distribute dialog with the weight or value of the split.

    Requirements: FR-SAP-0002
    """
    _name = 'incentive.target.distribute.line'
    _description = 'Distribute Target Line'
    _check_company_auto = True

    wizard_id = fields.Many2one('incentive.target.distribute.wizard', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='wizard_id.company_id')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    employee_id = fields.Many2one('hr.employee', string='Employee', required=True, check_company=True)
    weight = fields.Float(default=1.0, help="Used by the weighted method.")
    value = fields.Monetary(currency_field='currency_id', help="Used by the manual method.")


class IncentiveTargetApplyTemplateWizard(models.TransientModel):
    """The dialog of the Apply template button: draft targets of a template for one period.

    Requirements: FR-SAP-0003
    """
    _name = 'incentive.target.apply.template.wizard'
    _description = 'Apply Target Template'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    template_id = fields.Many2one('incentive.target.template', string='Template', required=True, check_company=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', check_company=True)
    region_id = fields.Many2one('incentive.region', string='Region', check_company=True)
    team_id = fields.Many2one('crm.team', string='Team', check_company=True)
    employee_ids = fields.Many2many('hr.employee', string='Employees', check_company=True)

    def action_apply(self):
        """Create the draft targets of the template for the period and open them.

        Requirements: FR-SAP-0003
        """
        self.ensure_one()
        targets = self.template_id.apply(
            self.date_from, self.date_to, pos_config=self.pos_config_id, employees=self.employee_ids,
            region=self.region_id, team=self.team_id)
        return {
            'type': 'ir.actions.act_window', 'name': self.env._("Draft Targets"), 'res_model': 'incentive.target',
            'view_mode': 'list,form', 'domain': [('id', 'in', targets.ids)], 'target': 'current',
        }

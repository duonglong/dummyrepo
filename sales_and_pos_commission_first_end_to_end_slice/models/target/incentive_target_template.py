from odoo import fields, models
from odoo.exceptions import UserError


class IncentiveTargetTemplate(models.Model):
    """A reusable set of target lines for a kind of store, role, territory or season.

    Requirements: FR-SAP-0003
    """
    _name = 'incentive.target.template'
    _description = 'Incentive Target Template'
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company,
        help="The company this template belongs to.")
    currency_id = fields.Many2one(related='company_id.currency_id')
    kind = fields.Selection(
        [('store_type', 'Store type'), ('role', 'Employee role'), ('territory', 'Territory'),
         ('season', 'Season')], required=True, default='role', help="What the template is made for.")
    line_ids = fields.One2many('incentive.target.template.line', 'template_id', string='Lines', copy=True)

    def apply(self, date_from, date_to, pos_config=None, employees=None, region=None, team=None):
        """Create the draft targets of the template for a period; never publish and never create one twice.

        Requirements: FR-SAP-0003

        A target that already exists (draft or published) for the same level, assignee, measure and period
        is left alone, so applying a template again creates nothing new. Returns the targets created.
        """
        self.ensure_one()
        if date_to < date_from:
            raise UserError(self.env._("The period cannot end before it starts."))
        targets = self.env['incentive.target']
        for line in self.line_ids:
            for values in line._target_values(date_from, date_to, pos_config, employees, region, team):
                if not self.env['incentive.target'].search_count(self._existing_domain(values), limit=1):
                    targets |= self.env['incentive.target'].create(values)
        return targets

    def _existing_domain(self, values):
        domain = [(key, '=', values.get(key)) for key in
                  ('company_id', 'level', 'measure', 'date_from', 'date_to', 'region_id', 'pos_config_id',
                   'team_id', 'employee_id')]
        return domain + [('state', 'in', ('draft', 'published')), ('parent_id', '=', False)]


class IncentiveTargetAssignment(models.Model):  # sdd-allow: model-split the actual_amount column is built here for EMPTY-39 (attainment); incentive_target_assignment.py is outside this task's paths
    """The actual the assignment reached, read by the historical split.

    Built for EMPTY-39 (the attainment snapshot fills it); the distribute wizard only reads it.

    Requirements: FR-SAP-0007
    """
    _inherit = 'incentive.target.assignment'

    actual_amount = fields.Monetary(
        currency_field='currency_id', copy=False, help="What the assignee reached in the period of the assignment.")

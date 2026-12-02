from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit

ADMIN_GROUP = 'sales_and_pos_commission_first_end_to_end_slice.group_incentive_admin'


class PosConfig(models.Model):
    _inherit = 'pos.config'

    incentive_default_employee_id = fields.Many2one(
        'hr.employee', string='Default Incentive Employee', ondelete='restrict', copy=False, index='btree_not_null',
        domain="[('company_id', '=', company_id), ('active', '=', True)]",
        help="Credited in full when no participant, salesperson or cashier can be credited for an order of this store.")

    @api.constrains('incentive_default_employee_id', 'company_id')
    def _check_incentive_default_employee(self):
        """The default employee works for the store's company.

        Requirements: FR-SAP-071
        """
        for config in self.filtered('incentive_default_employee_id'):
            employee = config.incentive_default_employee_id
            if employee.company_id != config.company_id:
                raise ValidationError(self.env._(
                    "%(employee)s belongs to the company %(employee_company)s, not to the company %(company)s of the store %(store)s.",
                    employee=employee.name, employee_company=employee.company_id.name,
                    company=config.company_id.name, store=config.name))

    @api.model_create_multi
    def create(self, vals_list):
        """Create stores; only an incentive administrator may set the default employee.

        Requirements: FR-SAP-071
        """
        if any(vals.get('incentive_default_employee_id') for vals in vals_list):
            self._check_incentive_default_right()
        configs = super().create(vals_list)
        configs._check_incentive_default_active()
        for config in configs.filtered('incentive_default_employee_id'):
            config._log_incentive_default(self.env['hr.employee'], config.incentive_default_employee_id)
        return configs

    def write(self, vals):
        """Write stores; only an incentive administrator changes the default employee, and the change is audited.

        Requirements: FR-SAP-071
        """
        if 'incentive_default_employee_id' not in vals:
            return super().write(vals)
        self._check_incentive_default_right()
        previous = {config.id: config.incentive_default_employee_id for config in self}
        result = super().write(vals)
        self._check_incentive_default_active()
        for config in self:
            if previous[config.id] != config.incentive_default_employee_id:
                config._log_incentive_default(previous[config.id], config.incentive_default_employee_id)
        return result

    def _check_incentive_default_active(self):
        """Refuse an archived default employee when it is set (archiving it later is not blocked: capture skips it)."""
        for config in self.filtered('incentive_default_employee_id'):
            if not config.incentive_default_employee_id.active:
                raise ValidationError(self.env._("%(employee)s is archived and cannot be the default employee.",
                                                 employee=config.incentive_default_employee_id.name))

    def _check_incentive_default_right(self):
        if not self.env.user.has_group(ADMIN_GROUP):
            raise AccessError(self.env._("Only an incentive administrator can set the default employee of a store."))

    def _log_incentive_default(self, old, new):
        self.ensure_one()
        audit.log(self.env, 'store_default_changed', self,
                  old={'employee_id': old.id, 'name': old.name or ''}, new={'employee_id': new.id, 'name': new.name or ''},
                  note=self.env._("Default incentive employee of the store changed"))

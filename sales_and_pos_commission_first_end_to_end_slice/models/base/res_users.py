from odoo import api, fields, models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit

INCENTIVE_PRIVILEGE_XMLID = 'sales_and_pos_commission_first_end_to_end_slice.privilege_incentives'


class ResUsers(models.Model):
    _inherit = 'res.users'

    incentive_employee_id = fields.Many2one(
        'hr.employee', string='Incentive Employee', ondelete='set null', copy=False, index='btree_not_null',
        help="The employee whose targets, earnings and statements this login may see. Leave empty for a login without incentives.")
    incentive_pos_config_ids = fields.Many2many(
        'pos.config', 'incentive_user_pos_config_rel', 'user_id', 'pos_config_id',
        string='Incentive Stores',
        help="The stores whose staff a supervisor follows. Leave empty for logins that are not supervisors.")

    _incentive_employee_uniq = models.UniqueIndex(
        '(incentive_employee_id) WHERE incentive_employee_id IS NOT NULL',
        'One login per employee: this employee is already linked to another user.')

    def _incentive_group_names(self):
        """Return {user id: sorted names of the Incentives groups held explicitly}."""
        groups = self.env.ref(INCENTIVE_PRIVILEGE_XMLID).group_ids
        return {user.id: sorted((user.group_ids & groups).mapped('name')) for user in self}

    @api.model_create_multi
    def create(self, vals_list):
        """Create users and audit the Incentives groups they start with.

        Requirements: FR-SAP-0066
        """
        users = super().create(vals_list)
        for user_id, names in users._incentive_group_names().items():
            if names:
                audit.log(self.env, 'access_group_changed', self.browse(user_id), old=[], new=names)
        return users

    def write(self, vals):
        """Write users and audit every change of their Incentives groups.

        Requirements: FR-SAP-0066
        """
        watches_groups = 'group_ids' in vals
        before = self._incentive_group_names() if watches_groups else {}
        result = super().write(vals)
        if watches_groups:
            for user_id, names in self._incentive_group_names().items():
                if names != before[user_id]:
                    audit.log(self.env, 'access_group_changed', self.browse(user_id), old=before[user_id], new=names)
        return result

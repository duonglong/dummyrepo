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


class ResGroups(models.Model):
    _inherit = 'res.groups'

    def write(self, vals):
        """Write groups and audit the Incentives group changes of the users added or removed.

        The group form's Users tab changes membership without calling res.users.write.

        Requirements: FR-SAP-0066
        """
        if 'user_ids' not in vals:
            return super().write(vals)
        incentive_groups = self.env.ref(INCENTIVE_PRIVILEGE_XMLID).group_ids
        watched = self & incentive_groups
        old_members = {group.id: set(group.user_ids.ids) for group in watched.sudo()}
        result = super().write(vals)
        added, removed = {}, {}
        for group in watched.sudo():
            for user_id in set(group.user_ids.ids) - old_members[group.id]:
                added.setdefault(user_id, set()).add(group.id)
            for user_id in old_members[group.id] - set(group.user_ids.ids):
                removed.setdefault(user_id, set()).add(group.id)
        users = self.env['res.users'].browse(added.keys() | removed.keys())
        for user_id, names in users._incentive_group_names().items():
            current = set(self.env['res.users'].browse(user_id).sudo().group_ids.ids)
            before_groups = (current - added.get(user_id, set())) | removed.get(user_id, set())
            old = sorted(incentive_groups.browse(before_groups & set(incentive_groups.ids)).mapped('name'))
            if old != names:
                audit.log(self.env, 'access_group_changed', self.env['res.users'].browse(user_id), old=old, new=names)
        return result

from odoo import _, api, models
from odoo.exceptions import AccessError, UserError

MAIN_APP = 'sales_and_pos_commission_first_end_to_end_slice'
EXPORT_GROUPS = (
    f'{MAIN_APP}.group_incentive_admin',
    f'{MAIN_APP}.group_incentive_reviewer',
    f'{MAIN_APP}.group_incentive_detail_viewer',
)


class IncentiveEmployeeExportMixin(models.AbstractModel):
    _name = 'incentive.employee.export.mixin'
    _description = 'Export guard of employee-level reports'

    def export_data(self, fields_to_export: list[str]) -> dict:
        """Refuse the export unless the user may see individual pay.

        Requirements: FR-SAP3-0019, BR-SAP3-0004
        """
        if not self._can_export_employee_data():
            raise AccessError(_("Only incentive administrators, finance/HR reviewers and compensation detail viewers may export employee-level figures."))
        return super().export_data(fields_to_export)

    def _can_export_employee_data(self) -> bool:
        groups = self.env['res.groups']
        for xml_id in EXPORT_GROUPS:
            groups |= self.env.ref(xml_id, raise_if_not_found=False) or groups
        return bool(groups & self.env.user.all_group_ids)


class IncentiveReadOnlyMixin(models.AbstractModel):
    _name = 'incentive.readonly.mixin'
    _description = 'Read-only report (a view has no table)'

    @api.model_create_multi
    def create(self, vals_list: list[dict]):
        raise UserError(_("Incentive reports are read-only."))

    def write(self, vals: dict) -> bool:
        raise UserError(_("Incentive reports are read-only."))

    def unlink(self) -> bool:
        raise UserError(_("Incentive reports are read-only."))

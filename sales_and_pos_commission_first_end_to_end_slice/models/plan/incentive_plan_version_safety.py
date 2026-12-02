from odoo import models

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan import safety


class IncentivePlanVersionSafety(models.Model):  # sdd-allow: model-split the task asks for the safety hook in its own file
    """Runs the rule safety checks when a version is put forward for approval.

    Requirements: FR-SAP-0017
    """
    _inherit = 'incentive.plan.version'

    def action_approve(self):
        """Approve versions in testing, unless a safety finding is listed; then refuse and change nothing.

        Requirements: FR-SAP-0017

        The approval rights are judged first, so a person who may not approve is told that. The
        findings are read with the rights of the caller. The approval runs in a savepoint, which
        a listed finding rolls back: the version stays in testing.
        """
        with self.env.cr.savepoint():
            result = super().action_approve()
            for version in self:
                found = safety.findings(version)
                if found:
                    raise IncentiveRefusal(self.env._(
                        "%(version)s cannot be approved:\n%(findings)s",
                        version=version.display_name, findings='\n'.join(finding.text for finding in found)),
                        'unsafe_version')
        return result

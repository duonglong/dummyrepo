"""Save-time check of the participants entered on a sales order or on one of its lines.

Requirements: FR-SAP-0022, FR-SAP-073
"""
from decimal import Decimal

from odoo.exceptions import ValidationError

from ..base.exceptions import SplitError
from ..calc import split
from ..calc.types import Share

FULL_CAP = Decimal('100')


def check_participants(order, line=None):
    """Raise ValidationError when the participants of ``order`` (or of its ``line``) break the plans' split rules.

    Requirements: FR-SAP-0022, FR-SAP-073

    The cap is the strictest of the active sales plan versions of the order's company and the roles are those
    every one of them allows. With no such version any role is accepted up to 100%.
    """
    rows = (line.incentive_participant_ids if line else order.incentive_participant_ids).filtered(
        lambda row: row.state == 'participant')
    cap, allowed = _limits(order)
    names = {row.role_id.name for row in rows}
    try:
        split.allocate(
            [Share(row.employee_id.id, row.role_id.name, Decimal(str(row.share_percent))) for row in rows],
            cap, names if allowed is None else allowed)
    except SplitError as error:
        raise ValidationError(str(error)) from error


def _limits(order):
    """Return the strictest cap and the roles every plan version in scope allows (None: every role)."""
    # sudo: a sales user may not read plan versions; only their cap and allowed roles are read, of the order's company.
    versions = order.env['incentive.plan.version'].sudo().search([
        ('state', '=', 'active'), ('company_id', '=', order.company_id.id), ('plan_id.channel', 'in', ('sale', 'both'))])
    cap = min((Decimal(str(version.split_cap_percent)) for version in versions), default=FULL_CAP)
    allowed = None
    for version in versions.filtered('allowed_role_ids'):
        names = set(version.allowed_role_ids.mapped('name'))
        allowed = names if allowed is None else allowed & names
    return cap, allowed

"""Credit split checks.

Requirements: NFR-SAP-0008
"""
from decimal import Decimal

from ..base.exceptions import SplitError
from .types import Share


def allocate(participants: list, cap: Decimal, allowed: set) -> list:
    """The shares when every role is allowed and their total stays within the cap.

    Requirements: FR-SAP-0021, BR-SAP-0003, NFR-SAP-0008
    """
    for share in participants:
        if share.role not in allowed:
            raise SplitError('Role %s is not allowed in this split' % share.role)
    excess = sum((share.percent for share in participants), Decimal('0')) - cap
    if excess > 0:
        raise SplitError('The split is over the cap by %s%%' % format(excess.normalize(), 'f'))
    return [Share(share.employee_id, share.role, share.percent) for share in participants]

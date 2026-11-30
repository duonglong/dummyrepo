from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.scope import is_manager_of

MODULE = 'sales_and_pos_commission_first_end_to_end_slice'

# kind -> (groups that may approve, whether the paid employee's manager may approve)
APPROVAL_RIGHTS = {
    'plan_version': (('admin', 'reviewer'), False),
    'adjustment': (('reviewer',), True),
    'write_off': (('reviewer',), False),
    'credit_change': ((), True),
    'statement': (('reviewer',), True),
    'dispute': (('reviewer',), False),
    'reopen': (('reviewer',), False),
}


def check_can_approve(record: "models.BaseModel", user: "res.users", kind: str) -> None:
    """Refuse the approval of ``record`` by ``user`` unless the role and the separation of duties allow it.

    Requirements: FR-SAP-0065, BR-SAP-0004

    Raises IncentiveRefusal code 'self_approval' when the user authored the record or is
    the employee it pays, and 'no_right' when the user holds none of the groups the kind
    needs (the system administrator group carries no approval right), or is no
    manager of the paid employee where only managers approve, or lacks the record's company.
    """
    env = record.env
    paid_employee = getattr(record, 'employee_id', env['hr.employee'])
    if record.create_uid == user or (paid_employee and paid_employee in user.incentive_employee_id | user.employee_ids):
        raise IncentiveRefusal(env._('You cannot approve an item you authored or that pays you.'), 'self_approval')
    group_names, manager_may = APPROVAL_RIGHTS[kind]
    has_group = any(user.has_group('%s.group_incentive_%s' % (MODULE, name)) for name in group_names)
    is_manager = manager_may and bool(paid_employee) and is_manager_of(user, paid_employee)
    if not (has_group or is_manager) or record.company_id not in user.company_ids:
        raise IncentiveRefusal(env._('You have no right to approve this item.'), 'no_right')

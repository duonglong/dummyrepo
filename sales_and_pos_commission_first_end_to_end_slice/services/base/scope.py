def manager_users(employee):
    """Return the users who manage ``employee``.

    Requirements: FR-SAP-0065

    The direct manager's user when there is one, else the leader of the sales team
    the employee's login belongs to, else nobody.
    """
    env = employee.env
    manager_user = employee.parent_id.user_id
    if manager_user:
        return manager_user
    if not employee.user_id:
        return env['res.users']
    team = env['crm.team.member'].search([('user_id', '=', employee.user_id.id)], limit=1).crm_team_id
    return team.user_id


def is_manager_of(user, employee):
    """Tell whether ``user`` manages ``employee``.

    Requirements: FR-SAP-0065
    """
    return user in manager_users(employee)

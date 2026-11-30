def manager_users(employee: "hr.employee") -> "res.users":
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
    teams = env['crm.team.member'].search([('user_id', '=', employee.user_id.id)]).crm_team_id
    return teams.user_id


def is_manager_of(user: "res.users", employee: "hr.employee") -> bool:
    """Tell whether ``user`` manages ``employee``.

    Requirements: FR-SAP-0065
    """
    return user in manager_users(employee)

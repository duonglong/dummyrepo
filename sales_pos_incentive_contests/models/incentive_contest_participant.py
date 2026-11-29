from odoo import _, fields, models

from .incentive_contest import IncentiveRefusal


class IncentiveContestParticipant(models.Model):
    """Requirements: FR-SAP2-0001. One employee's row on a contest leaderboard; it never holds money."""
    _name = 'incentive.contest.participant'
    _description = 'Contest participant'
    _check_company_auto = True
    _order = 'contest_id, rank, id'

    contest_id = fields.Many2one(
        'incentive.contest', required=True, ondelete='restrict', index=True, check_company=True)
    employee_id = fields.Many2one(
        'hr.employee', required=True, ondelete='restrict', index=True, check_company=True)
    pos_config_id = fields.Many2one('pos.config', ondelete='set null', check_company=True)
    team_id = fields.Many2one('crm.team', ondelete='set null', check_company=True)
    cost_holder = fields.Selection([('store', 'Store'), ('team', 'Team')])
    added_manually = fields.Boolean()
    is_eligible = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', related='contest_id.company_id', store=True, index=True)
    visibility = fields.Selection(related='contest_id.visibility', store=True)
    measure_value = fields.Float(digits=(16, 4))
    secondary_value = fields.Float(digits=(16, 4))
    reached_on = fields.Date()
    rank = fields.Integer()
    last_milestone_id = fields.Many2one('incentive.contest.milestone', ondelete='set null')
    milestone_reached_ids = fields.Many2many(
        'incentive.contest.milestone', 'incentive_contest_participant_milestone_rel',
        'participant_id', 'milestone_id', string='Milestones reached')
    points = fields.Integer()
    prize_label = fields.Char()
    viewer_employee_ids = fields.Many2many(
        'hr.employee', 'incentive_contest_participant_viewer_rel', 'participant_id', 'employee_id',
        string='Employees who see this row')

    _contest_employee_uniq = models.Constraint(
        'UNIQUE (contest_id, employee_id)', 'An employee can appear only once on a contest.')

    def unlink(self):
        """Requirements: FR-SAP2-0023. Participants of a contest are never deleted."""
        raise IncentiveRefusal('in_use', _('Participants are part of the pay history and cannot be deleted.'))

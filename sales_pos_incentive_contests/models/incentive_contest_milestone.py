from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class IncentiveContestMilestone(models.Model):
    """Requirements: FR-SAP2-0001. A threshold of the contest measure that can carry a prize."""
    _name = 'incentive.contest.milestone'
    _description = 'Contest milestone'
    _check_company_auto = True
    _order = 'contest_id, sequence, threshold'

    contest_id = fields.Many2one(
        'incentive.contest', required=True, ondelete='cascade', index=True, check_company=True)
    sequence = fields.Integer(default=10)
    threshold = fields.Float(digits=(16, 4), required=True)
    label = fields.Char(required=True, translate=True)
    company_id = fields.Many2one(
        'res.company', related='contest_id.company_id', store=True, index=True)

    _threshold_positive = models.Constraint(
        'CHECK (threshold > 0)', 'The milestone threshold must be greater than zero.')
    _contest_threshold_uniq = models.Constraint(
        'UNIQUE (contest_id, threshold)', 'A contest cannot have two milestones with the same threshold.')

    @api.constrains('contest_id')
    def _check_prizes_contest(self) -> None:
        """Requirements: FR-SAP2-0016. A milestone cannot move away from the contest of its prizes."""
        prizes = self.env['incentive.contest.prize'].search([('milestone_id', 'in', self.ids)])
        if prizes.filtered(lambda p: p.contest_id != p.milestone_id.contest_id):
            raise ValidationError(_('A milestone cannot move to another contest while its prizes belong to this one.'))

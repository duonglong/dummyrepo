from odoo import fields, models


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

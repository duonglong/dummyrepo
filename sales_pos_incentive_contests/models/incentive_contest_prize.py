from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from .incentive_contest import MONEY_GROUPS

AWARD_TYPES = [
    ('points', 'Points'),
    ('badge', 'Badge'),
    ('cash', 'Cash prize'),
    ('non_cash', 'Non-cash recognition'),
]


class IncentiveContestPrize(models.Model):
    """Requirements: FR-SAP2-0016, FR-SAP2-0026, NFR-SAP2-0002. A prize by rank range or milestone with its cost."""
    _name = 'incentive.contest.prize'
    _description = 'Contest prize'
    _check_company_auto = True
    _order = 'contest_id, basis, rank_from, id'

    contest_id = fields.Many2one(
        'incentive.contest', required=True, ondelete='cascade', index=True, check_company=True)
    basis = fields.Selection([('rank', 'Rank range'), ('milestone', 'Milestone')], required=True, default='rank')
    rank_from = fields.Integer()
    rank_to = fields.Integer()
    milestone_id = fields.Many2one(
        'incentive.contest.milestone', ondelete='restrict', check_company=True,
        domain="[('contest_id', '=', contest_id)]")
    award_type = fields.Selection(AWARD_TYPES, required=True)
    amount = fields.Monetary(currency_field='currency_id', groups=MONEY_GROUPS)
    cost_value = fields.Monetary(currency_field='currency_id', groups=MONEY_GROUPS)
    points = fields.Integer()
    badge_name = fields.Char(translate=True)
    description = fields.Char(translate=True)
    currency_id = fields.Many2one('res.currency', related='contest_id.currency_id', store=True)
    company_id = fields.Many2one(
        'res.company', related='contest_id.company_id', store=True, index=True)
    rank_count = fields.Integer(compute='_compute_rank_count')
    cost = fields.Monetary(
        compute='_compute_cost', currency_field='currency_id', groups=MONEY_GROUPS,
        help='Budget cost of the prize for one winner: the amount of a cash prize, the cost value of a '
             'non-cash recognition, nothing for points and badges.')

    _rank_from_positive = models.Constraint(
        "CHECK (basis != 'rank' OR rank_from >= 1)", 'The first rank of a prize must be 1 or more.')
    _rank_range_ordered = models.Constraint(
        "CHECK (basis != 'rank' OR rank_to >= rank_from)",
        'The last rank of a prize cannot be before its first rank.')
    _milestone_required = models.Constraint(
        "CHECK (basis != 'milestone' OR milestone_id IS NOT NULL)",
        'A milestone prize needs a milestone.')
    _cash_needs_amount = models.Constraint(
        "CHECK (award_type != 'cash' OR COALESCE(amount, 0) > 0)", 'A cash prize needs an amount above zero.')
    _non_cash_needs_cost = models.Constraint(
        "CHECK (award_type != 'non_cash' OR COALESCE(cost_value, 0) >= 0)",
        'A non-cash prize needs a cost value of zero or more.')

    @api.constrains('milestone_id', 'contest_id')
    def _check_milestone_contest(self) -> None:
        """Requirements: FR-SAP2-0016. A milestone prize hangs on a milestone of its own contest."""
        if self.filtered(lambda p: p.milestone_id and p.milestone_id.contest_id != p.contest_id):
            raise ValidationError(_('The milestone of a prize must belong to the prize\'s contest.'))

    @api.depends('basis', 'rank_from', 'rank_to')
    def _compute_rank_count(self) -> None:
        """Requirements: FR-SAP2-0016. Number of ranks a rank prize covers."""
        for prize in self:
            prize.rank_count = prize.rank_to - prize.rank_from + 1 if prize.basis == 'rank' else 0

    @api.depends('award_type', 'amount', 'cost_value')
    def _compute_cost(self) -> None:
        """Requirements: FR-SAP2-0016. Points and badges cost nothing against the budget."""
        for prize in self:
            if prize.award_type == 'cash':
                prize.cost = prize.amount
            elif prize.award_type == 'non_cash':
                prize.cost = prize.cost_value
            else:
                prize.cost = 0.0

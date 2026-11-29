from odoo import _, api, fields, models

from .incentive_contest import IncentiveRefusal
from .incentive_contest_prize import AWARD_TYPES


class IncentiveContestAward(models.Model):
    """Requirements: FR-SAP2-0016, FR-SAP2-0023. One prize won by one participant; never deleted."""
    _name = 'incentive.contest.award'
    _description = 'Contest award'
    _check_company_auto = True
    _order = 'contest_id, id'

    contest_id = fields.Many2one(
        'incentive.contest', required=True, ondelete='restrict', index=True, check_company=True)
    participant_id = fields.Many2one(
        'incentive.contest.participant', required=True, ondelete='restrict', index=True, check_company=True)
    employee_id = fields.Many2one(
        'hr.employee', related='participant_id.employee_id', store=True, index=True)
    prize_id = fields.Many2one(
        'incentive.contest.prize', ondelete='restrict', check_company=True,
        help='Empty for campaign overlay awards.')
    award_type = fields.Selection(AWARD_TYPES, required=True)
    amount = fields.Monetary(currency_field='currency_id')
    cost_value = fields.Monetary(
        currency_field='currency_id',
        help='Budget cost: the amount for cash, the cost value for non-cash recognition, zero otherwise.')
    unscaled_amount = fields.Monetary(currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', related='contest_id.currency_id', store=True)
    company_id = fields.Many2one(
        'res.company', related='contest_id.company_id', store=True, index=True)
    state = fields.Selection([
        ('proposed', 'Proposed'),
        ('approved', 'Approved'),
        ('fulfilled', 'Fulfilled'),
        ('refused', 'Refused'),
        ('cancelled', 'Cancelled'),
    ], required=True, default='proposed', index=True)
    approver_id = fields.Many2one('res.users', ondelete='restrict')
    decided_at = fields.Datetime()
    refusal_reason = fields.Text()
    adjustment_id = fields.Many2one('incentive.earning.adjustment', ondelete='restrict')
    fulfilled_at = fields.Date()
    fulfilment_note = fields.Text()
    cost_pos_config_id = fields.Many2one('pos.config', check_company=True)
    cost_team_id = fields.Many2one('crm.team', check_company=True)

    _prize_award_uniq = models.UniqueIndex(
        "(contest_id, participant_id, prize_id) WHERE state != 'cancelled' AND prize_id IS NOT NULL",
        'This participant already has a live award for this prize.')
    _overlay_award_uniq = models.UniqueIndex(
        "(contest_id, participant_id) WHERE state != 'cancelled' AND prize_id IS NULL",
        'This participant already has a live overlay award in this contest.')

    @api.model_create_multi
    def create(self, vals_list):
        """Requirements: FR-SAP2-0016. Pending state changes are written first so a cancelled award frees its slot."""
        self.flush_model(['state'])
        return super().create(vals_list)

    def unlink(self):
        """Requirements: FR-SAP2-0023. Awards are never deleted."""
        raise IncentiveRefusal('in_use', _('Awards are pay history and cannot be deleted.'))

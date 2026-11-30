from odoo import fields, models

from .incentive_audit_event import main_app_defines


class IncentiveEarningAdjustment(models.Model):
    """Requirements: FR-SAP2-0016. Link of a recognition adjustment to the contest award it pays.

    Extends the main app's adjustment; until the main app defines it, this class
    declares a minimal stand-in of the same name.
    """
    _name = 'incentive.earning.adjustment'
    _inherit = ['incentive.earning.adjustment'] if main_app_defines('incentive.earning.adjustment') else []
    _description = None if main_app_defines('incentive.earning.adjustment') else 'Incentive earning adjustment'

    contest_award_id = fields.Many2one(
        'incentive.contest.award', string='Contest award', ondelete='restrict', index='btree_not_null',
        copy=False)

    _contest_award_uniq = models.UniqueIndex(
        '(contest_award_id) WHERE contest_award_id IS NOT NULL',
        'A contest award can be paid by one adjustment only.')

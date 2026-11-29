from odoo import _, fields, models

from .incentive_audit_event import main_app_defines
from .incentive_contest import IncentiveRefusal

if not main_app_defines('incentive.credit'):

    class IncentiveCreditStandIn(models.Model):
        """Stand-in of the main app's credit until it is built."""
        _name = 'incentive.credit'
        _description = 'Incentive credit'

        name = fields.Char()


class IncentiveContestEntry(models.Model):
    """Requirements: FR-SAP2-0001. A credited sale left out of a contest measure, with its reason."""
    _name = 'incentive.contest.entry'
    _description = 'Contest excluded sale'
    _check_company_auto = True
    _order = 'contest_id, date desc, id'

    contest_id = fields.Many2one(
        'incentive.contest', required=True, ondelete='cascade', index=True, check_company=True)
    participant_id = fields.Many2one(
        'incentive.contest.participant', required=True, ondelete='cascade', index=True, check_company=True)
    credit_id = fields.Many2one('incentive.credit', required=True, ondelete='restrict', index=True)
    source_label = fields.Char()
    date = fields.Date()
    excluded_reason = fields.Selection([
        ('margin', 'Margin below minimum'),
        ('returned', 'Returned'),
        ('duplicate_customer', 'Duplicate customer'),
        ('under_review', 'Under review'),
    ], required=True)
    value_left_out = fields.Float(digits=(16, 4))
    company_id = fields.Many2one(
        'res.company', related='contest_id.company_id', store=True, index=True)

    _entry_uniq = models.Constraint(
        'UNIQUE (contest_id, participant_id, credit_id, excluded_reason)',
        'A sale is listed once per participant and reason.')

    def unlink(self):
        """Requirements: FR-SAP2-0023. Entries are rebuilt by the refresh, never deleted by users."""
        raise IncentiveRefusal('in_use', _('Excluded sales cannot be deleted.'))

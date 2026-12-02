from odoo import fields, models


class IncentivePeriodAnomaly(models.Model):
    """One finding of a period preview, pointing at the record that needs a look.

    Requirements: FR-SAP-0048
    """
    _name = 'incentive.period.anomaly'
    _description = 'Incentive Period Anomaly'
    _order = 'period_id, kind, id'
    _check_company_auto = True

    period_id = fields.Many2one('incentive.period', required=True, ondelete='cascade', index=True, readonly=True)
    company_id = fields.Many2one('res.company', related='period_id.company_id', store=True, index=True)
    kind = fields.Selection([
        ('missing_attribution', 'Missing attribution'),
        ('late_sync', 'Late sync'),
        ('held', 'Held'),
        ('unusual_override', 'Unusual override'),
    ], required=True, readonly=True)
    res_model = fields.Char(string='Model', readonly=True)
    res_id = fields.Many2oneReference(string='Record', model_field='res_model', readonly=True)
    text = fields.Char(readonly=True)

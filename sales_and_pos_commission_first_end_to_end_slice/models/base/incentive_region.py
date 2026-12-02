from odoo import fields, models


class IncentiveRegion(models.Model):
    """A named group of stores (tills) of one company, used by targets and by the contests app.

    Requirements: FR-SAP-0001
    """
    _name = 'incentive.region'
    _description = 'Incentive Region'
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', required=True, index=True, default=lambda self: self.env.company,
        help="The company whose stores this region groups.")
    pos_config_ids = fields.Many2many(
        'pos.config', 'incentive_region_pos_config_rel', 'region_id', 'pos_config_id',
        string='Stores', check_company=True,
        help="The tills of this region. A till of another company is refused.")

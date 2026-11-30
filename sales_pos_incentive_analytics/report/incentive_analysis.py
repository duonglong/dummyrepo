from odoo import fields, models
from odoo.models import MetaModel
from odoo.tools import SQL

from ..models.mixins import MAIN_APP
from ..services import sql as sql_services

BASIS_LABELS = [
    ('plan_currency', 'incentive amount in plan currency'),
    ('company_currency', 'incentive amount in company currency'),
    ('credited_sales', 'credited sales on the plan basis'),
    ('credited_margin', 'credited margin'),
    ('collected_cash', 'collected cash from invoice payments'),
    ('target_value', 'target value'),
    ('attainment_percent', 'attainment percent'),
    ('forecast_run_rate', 'forecast (run rate)'),
    ('forecast_run_rate_quotes', 'forecast (run rate plus weighted quotations)'),
]
STATE_BUCKETS = [(name, name.capitalize()) for name in sql_services.ALL_BUCKETS]
ROW_KINDS = [('earning', 'Earning'), ('adjustment', 'Adjustment'), ('estimate', 'Estimate'), ('credit', 'Credit')]
# one id range per branch: the id of a row is its source id times the number of branches plus the offset
BRANCH_OFFSETS = {kind: offset for offset, (kind, _label) in enumerate(ROW_KINDS)}
SOURCE_MODELS = {
    'earning': 'earning', 'adjustment': 'earning.adjustment', 'estimate': 'estimate', 'credit': 'credit',
}


def _main_many2one(comodel_name: str, **kwargs) -> fields.Field:
    """Return a Many2one to a model of the main incentive app, or a plain id column while it has not defined it.

    The main app builds its ledger models task by task; a Many2one to a model that is not
    in the registry stops the whole registry from loading. Once the main app defines the
    model the column becomes the relation, with no change here.
    """
    main_models = {getattr(cls, '_name', None) for cls in MetaModel._module_to_models__.get(MAIN_APP, [])}
    if comodel_name in main_models:
        return fields.Many2one(comodel_name, **kwargs)
    return fields.Integer(**kwargs)


class IncentiveAnalysis(models.Model):
    """Employee-level incentive analysis: one read-only row per earning, adjustment, estimate or credit.

    Requirements: FR-SAP3-0001, FR-SAP3-0002, FR-SAP3-0003, FR-SAP3-0017, FR-SAP3-0018,
    BR-SAP3-0002, BR-SAP3-0003, BR-SAP3-0004
    """
    _name = 'incentive.analysis'
    _description = 'Incentive Analysis'
    _inherit = ['incentive.readonly.mixin', 'incentive.employee.export.mixin']
    _auto = False
    _order = 'date desc, id desc'

    # Source
    row_kind = fields.Selection(ROW_KINDS, string='Kind', readonly=True)
    earning_id = _main_many2one('incentive.earning', string='Earning', readonly=True)
    adjustment_id = _main_many2one('incentive.earning.adjustment', string='Adjustment', readonly=True)
    estimate_id = _main_many2one('incentive.estimate', string='Estimate', readonly=True)
    credit_id = _main_many2one('incentive.credit', string='Credit', readonly=True)
    source_model = fields.Char(string='Source Model', readonly=True)
    source_id = fields.Integer(string='Source Record', readonly=True)
    basis_label = fields.Selection(BASIS_LABELS, string='Basis', readonly=True)
    reason_code_id = fields.Many2one('incentive.reason.code', string='Reason', readonly=True)
    # Dimensions
    date = fields.Date(readonly=True)
    period_id = _main_many2one('incentive.period', string='Period', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    employee_id = fields.Many2one('hr.employee', string='Employee', readonly=True)
    role_id = fields.Many2one('incentive.attribution.role', string='Role', readonly=True)
    pos_config_id = fields.Many2one('pos.config', string='Store', readonly=True)
    pos_session_id = fields.Many2one('pos.session', string='POS Session', readonly=True)
    team_id = fields.Many2one('crm.team', string='Sales Team', readonly=True)
    plan_id = _main_many2one('incentive.plan', string='Plan', readonly=True)
    version_id = _main_many2one('incentive.plan.version', string='Plan Version', readonly=True)
    rule_id = _main_many2one('incentive.rule', string='Rule', readonly=True)
    product_id = fields.Many2one('product.product', string='Product', readonly=True)
    product_categ_id = fields.Many2one('product.category', string='Category', readonly=True)
    channel = fields.Selection([('pos', 'POS'), ('sale', 'Sales')], readonly=True)
    state_bucket = fields.Selection(STATE_BUCKETS, string='State', readonly=True)
    tier_label = fields.Char(string='Tier', readonly=True)
    attainment_percent = fields.Float(string='Attainment (percent)', readonly=True, aggregator='max')
    # Money by state, in company currency
    company_currency_id = fields.Many2one('res.currency', string='Company Currency', readonly=True)
    amount_estimated = fields.Monetary(
        string='Estimated (company currency)', currency_field='company_currency_id', readonly=True,
        help="Quotation estimates: money expected, not yet owed.")
    amount_pending = fields.Monetary(
        string='Pending (company currency)', currency_field='company_currency_id', readonly=True)
    amount_earned = fields.Monetary(
        string='Earned (company currency)', currency_field='company_currency_id', readonly=True)
    amount_held = fields.Monetary(
        string='Held (company currency)', currency_field='company_currency_id', readonly=True)
    amount_approved = fields.Monetary(
        string='Approved (company currency)', currency_field='company_currency_id', readonly=True,
        help="Approved earnings and approved adjustments not yet in a payroll batch.")
    amount_exported = fields.Monetary(
        string='Exported (company currency)', currency_field='company_currency_id', readonly=True)
    amount_reconciled = fields.Monetary(
        string='Reconciled (company currency)', currency_field='company_currency_id', readonly=True)
    amount_cost = fields.Monetary(
        string='Incentive cost (company currency)', currency_field='company_currency_id', readonly=True,
        help="Earned, held, approved, exported and reconciled amounts.")
    amount_liability = fields.Monetary(
        string='Liability (company currency)', currency_field='company_currency_id', readonly=True,
        help="Earned, held and approved amounts not yet in a payroll batch.")
    # Bases, in company currency
    credited_sales = fields.Monetary(
        string='Credited sales (plan basis)', currency_field='company_currency_id', readonly=True,
        help="The credit net amounts under each plan's basis, not accounting figures.")
    credited_invoiced = fields.Monetary(
        string='Credited invoiced sales (plan basis)', currency_field='company_currency_id', readonly=True)
    credited_margin = fields.Monetary(
        string='Credited margin', currency_field='company_currency_id', readonly=True)
    collected_cash = fields.Monetary(
        string='Collected cash (invoice payments)', currency_field='company_currency_id', readonly=True)
    quantity = fields.Float(readonly=True)
    transaction_count = fields.Integer(string='Transactions', readonly=True)
    # Plan currency, per row
    currency_id = fields.Many2one('res.currency', string='Plan Currency', readonly=True)
    amount = fields.Monetary(
        string='Incentive amount (plan currency)', currency_field='currency_id', readonly=True, aggregator=None,
        help="The amount in the plan currency, shown per row and never summed.")

    def action_open_source(self) -> dict:
        """Open the main app's form of the record this row comes from, if the user may read it.

        Requirements: FR-SAP3-0003
        """
        self.ensure_one()
        source = self.env[self.source_model].browse(self.source_id)
        source.check_access('read')
        return {
            'type': 'ir.actions.act_window', 'res_model': source._name, 'res_id': source.id,
            'view_mode': 'form', 'views': [(False, 'form')], 'target': 'current',
        }

    @property
    def _table_sql(self) -> SQL:
        """Return the earning, adjustment, estimate and credit branches as one subquery.

        Requirements: FR-SAP3-0001, FR-SAP3-0018
        """
        branches = (self._earning_branch(), self._adjustment_branch(), self._estimate_branch(), self._credit_branch())
        return SQL("(%s)", SQL(" UNION ALL ").join(branches))

    def _select(self, kind: str, source_alias: str, values: dict[str, SQL]) -> SQL:
        """Return the select list of a branch: its own columns, typed NULL for the fields it has none of.

        The id of a row is its source id times the number of branches plus the branch offset, so the
        ids of the four branches never meet.
        """
        values = dict(values)
        values['id'] = SQL("%s.id * %s + %s", SQL.identifier(source_alias), len(ROW_KINDS), BRANCH_OFFSETS[kind])
        values['row_kind'] = SQL("%s", kind)
        values['source_model'] = SQL("%s", 'incentive.' + SOURCE_MODELS[kind])
        values['source_id'] = SQL("%s.id", SQL.identifier(source_alias))
        values[kind + '_id'] = SQL("%s.id", SQL.identifier(source_alias))
        return SQL(", ").join(
            SQL("%s AS %s", values.get(name, SQL("NULL::%s", SQL(field.column_type[1]))), SQL.identifier(name))
            for name, field in self._fields.items() if field.store)

    def _earning_branch(self) -> SQL:
        buckets = sql_services.bucket_case(SQL("e.state"), 'earning', sql_services.to_company(SQL("e.amount")), SQL("e.batch_id"))
        values = {
            'basis_label': SQL("'company_currency'"), 'date': SQL("e.date"), 'period_id': SQL("e.period_id"),
            'company_id': SQL("e.company_id"), 'employee_id': SQL("e.employee_id"), 'role_id': SQL("e.role_id"),
            'pos_config_id': SQL("e.pos_config_id"), 'pos_session_id': SQL("po.session_id"),
            'team_id': SQL("e.team_id"), 'plan_id': SQL("e.plan_id"), 'version_id': SQL("e.version_id"),
            'rule_id': SQL("e.rule_id"), 'product_id': SQL("pp.id"), 'product_categ_id': SQL("pt.categ_id"),
            'channel': SQL("CASE WHEN e.pos_order_id IS NULL THEN 'sale' ELSE 'pos' END"),
            'state_bucket': SQL("e.state"), 'tier_label': SQL("e.tier_label"),
            'attainment_percent': SQL("e.attainment_percent"), 'company_currency_id': SQL("cc.id"),
            'currency_id': SQL("e.currency_id"), 'amount': SQL("e.amount"),
            **buckets,
        }
        return SQL("""
            SELECT %(select)s
              FROM incentive_earning e
              LEFT JOIN pos_order po ON po.id = e.pos_order_id
              LEFT JOIN pos_order_line pol ON pol.id = e.pos_line_id
              LEFT JOIN sale_order_line sol ON sol.id = e.sale_line_id
              LEFT JOIN product_product pp ON pp.id = COALESCE(pol.product_id, sol.product_id)
              LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
              %(rates)s
             WHERE e.state IN %(states)s""",
            select=self._select('earning', 'e', values),
            rates=sql_services.rate_joins(SQL("e.currency_id"), SQL("e.company_id"), SQL("e.date")),
            states=tuple(sql_services.EARNING_BUCKETS))

    def _adjustment_branch(self) -> SQL:
        buckets = sql_services.bucket_case(
            SQL("a.state"), 'adjustment', sql_services.to_company(SQL("a.amount")), SQL("a.batch_id"), SQL("b.state"))
        values = {
            'basis_label': SQL("'company_currency'"), 'reason_code_id': SQL("a.reason_code_id"),
            'date': SQL("a.date"), 'period_id': SQL("a.period_id"), 'company_id': SQL("a.company_id"),
            'employee_id': SQL("a.employee_id"), 'pos_config_id': SQL("a.pos_config_id"),
            'team_id': SQL("a.team_id"), 'plan_id': SQL("v.plan_id"), 'version_id': SQL("a.version_id"),
            'channel': SQL("CASE WHEN a.pos_config_id IS NULL THEN 'sale' ELSE 'pos' END"),
            'state_bucket': SQL(
                "CASE WHEN a.batch_id IS NULL THEN 'approved' WHEN b.state = 'reconciled' THEN 'reconciled' "
                "ELSE 'exported' END"),
            'company_currency_id': SQL("cc.id"), 'currency_id': SQL("a.currency_id"), 'amount': SQL("a.amount"),
            **buckets,
        }
        return SQL("""
            SELECT %(select)s
              FROM incentive_earning_adjustment a
              LEFT JOIN incentive_payout_batch b ON b.id = a.batch_id
              LEFT JOIN incentive_plan_version v ON v.id = a.version_id
              %(rates)s
             WHERE a.state = 'approved'
               AND NOT EXISTS (
                   SELECT 1 FROM incentive_earning oe
                     JOIN incentive_reason_code rc_auto ON rc_auto.id = a.reason_code_id
                    WHERE oe.id = a.original_earning_id AND oe.state = 'reversed' AND rc_auto.is_automatic)""",
            select=self._select('adjustment', 'a', values),
            rates=sql_services.rate_joins(SQL("a.currency_id"), SQL("a.company_id"), SQL("a.date")))

    def _estimate_branch(self) -> SQL:
        buckets = sql_services.bucket_case(
            SQL("'estimated'"), 'estimate', sql_services.to_company(SQL("e.amount")), SQL("NULL"))
        values = {
            'basis_label': SQL("'company_currency'"), 'date': SQL("COALESCE(so.date_order::date, e.create_date::date)"),
            'company_id': SQL("e.company_id"), 'employee_id': SQL("e.employee_id"), 'team_id': SQL("so.team_id"),
            'plan_id': SQL("v.plan_id"), 'version_id': SQL("e.version_id"), 'rule_id': SQL("e.rule_id"),
            'channel': SQL("'sale'"), 'state_bucket': SQL("'estimated'"),
            'company_currency_id': SQL("cc.id"), 'currency_id': SQL("e.currency_id"), 'amount': SQL("e.amount"),
            **buckets,
        }
        return SQL("""
            SELECT %(select)s
              FROM incentive_estimate e
              LEFT JOIN sale_order so ON so.id = e.sale_order_id
              LEFT JOIN incentive_plan_version v ON v.id = e.version_id
              %(rates)s""",
            select=self._select('estimate', 'e', values),
            rates=sql_services.rate_joins(
                SQL("e.currency_id"), SQL("e.company_id"), SQL("COALESCE(so.date_order::date, e.create_date::date)")))

    def _credit_branch(self) -> SQL:
        values = {
            'basis_label': SQL("'credited_sales'"), 'date': SQL("c.date"), 'period_id': SQL("c.period_id"),
            'company_id': SQL("c.company_id"), 'employee_id': SQL("c.employee_id"), 'role_id': SQL("c.role_id"),
            'pos_config_id': SQL("c.pos_config_id"), 'pos_session_id': SQL("c.pos_session_id"),
            'team_id': SQL("c.team_id"), 'plan_id': SQL("v.plan_id"), 'version_id': SQL("c.version_id"),
            'product_id': SQL("c.product_id"), 'product_categ_id': SQL("pt.categ_id"),
            'channel': SQL("CASE WHEN c.pos_config_id IS NULL THEN 'sale' ELSE 'pos' END"),
            'company_currency_id': SQL("cc.id"), 'currency_id': SQL("c.currency_id"),
            'credited_sales': sql_services.to_company(SQL("c.net_amount")),
            'credited_margin': sql_services.to_company(SQL("c.margin_amount")),
            'collected_cash': sql_services.to_company(SQL("c.collected_amount")),
            'quantity': SQL("c.quantity"), 'transaction_count': SQL("1"),
        }
        return SQL("""
            SELECT %(select)s
              FROM incentive_credit c
              LEFT JOIN incentive_plan_version v ON v.id = c.version_id
              LEFT JOIN product_product pp ON pp.id = c.product_id
              LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
              %(rates)s
             WHERE c.excluded_reason IS NULL OR c.excluded_reason = ''""",
            select=self._select('credit', 'c', values),
            rates=sql_services.rate_joins(SQL("c.currency_id"), SQL("c.company_id"), SQL("c.date")))

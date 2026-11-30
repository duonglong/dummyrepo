"""Ratio-of-sums aggregates of the analytics views.

A ratio shown in a pivot or a group total is the sum of its numerator over the sum of
its denominator, never a sum or an average of row ratios (FR-SAP3-0011).
"""
from collections.abc import Callable

from odoo import fields, models
from odoo.orm.models import parse_read_group_spec
from odoo.orm.query import TableSQL
from odoo.tools import SQL

RATIO_OPERANDS: dict[str, tuple[str, str]] = {
    'cost_to_sales': ('amount_cost', 'credited_sales'),
    'cost_to_margin': ('amount_cost', 'credited_margin'),
}


def ratio_sql(table: TableSQL, numerator: str, denominator: str, factor: int = 100) -> SQL:
    """Return SUM(numerator) / NULLIF(SUM(denominator), 0) * factor: NULL when the denominator sums to 0.

    Requirements: FR-SAP3-0011
    """
    return SQL(
        "SUM(%s) / NULLIF(SUM(%s), 0) * %s",
        table[numerator], table[denominator], factor,
    )


RATIO_SQL: dict[str, Callable[[TableSQL], SQL]] = {
    name: (lambda table, operands=operands: ratio_sql(table, *operands))
    for name, operands in RATIO_OPERANDS.items()
}


class IncentiveRatioMixin(models.AbstractModel):
    _name = 'incentive.ratio.mixin'
    _description = 'Ratio of sums aggregate'

    currency_id = fields.Many2one('res.currency', readonly=True)
    amount_cost = fields.Monetary(readonly=True)
    credited_sales = fields.Monetary(readonly=True)
    credited_margin = fields.Monetary(readonly=True)
    cost_to_sales = fields.Float(readonly=True, aggregator='sum')  # sdd-allow: money-float percentage of two sums, not an amount
    cost_to_margin = fields.Float(readonly=True, aggregator='sum')  # sdd-allow: money-float percentage of two sums, not an amount

    def _read_group_select(self, table: TableSQL, aggregate_spec: str) -> SQL:
        """Return the ratio-of-sums SQL for the sum of a ratio field, the native aggregate for any other.

        The ratio field and its two operands must be readable by the user.

        Requirements: FR-SAP3-0011
        """
        if aggregate_spec != '__count':
            fname, property_name, func = parse_read_group_spec(aggregate_spec)
            if fname in RATIO_SQL and fname in self._fields and func == 'sum' and not property_name:
                for name in (fname, *RATIO_OPERANDS[fname]):
                    self.check_field_access(self._fields[name], 'read')
                return RATIO_SQL[fname](table)
        return super()._read_group_select(table, aggregate_spec)

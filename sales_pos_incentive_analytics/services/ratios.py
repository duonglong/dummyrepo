"""Ratio-of-sums aggregates of the analytics views.

A ratio shown in a pivot or a group total is the sum of its numerator over the sum of
its denominator, never a sum or an average of row ratios (FR-SAP3-0011).
"""
from collections.abc import Callable

from odoo import models
from odoo.orm.models import parse_read_group_spec
from odoo.tools import SQL

PERCENT = 100


def ratio_sql(table, numerator: str, denominator: str, factor: int = PERCENT) -> SQL:
    """Return SUM(numerator) / NULLIF(SUM(denominator), 0) * factor: NULL when the denominator sums to 0.

    Requirements: FR-SAP3-0011
    """
    return SQL(
        "SUM(%s) / NULLIF(SUM(%s), 0) * %s",
        table[numerator], table[denominator], factor,
    )


RATIO_SQL: dict[str, Callable] = {
    'cost_to_sales': lambda table: ratio_sql(table, 'amount_cost', 'credited_sales'),
    'cost_to_margin': lambda table: ratio_sql(table, 'amount_cost', 'credited_margin'),
}


class IncentiveRatioMixin(models.AbstractModel):
    _name = 'incentive.ratio.mixin'
    _description = 'Ratio of sums aggregate'

    def _read_group_select(self, table, aggregate_spec):
        """Return the ratio-of-sums SQL for a ratio field, the native aggregate for any other.

        Requirements: FR-SAP3-0011
        """
        if aggregate_spec != '__count':
            fname = parse_read_group_spec(aggregate_spec)[0]
            if fname in RATIO_SQL:
                if fname in self._fields:
                    self._check_field_access(self._fields[fname], 'read')
                return RATIO_SQL[fname](table)
        return super()._read_group_select(table, aggregate_spec)

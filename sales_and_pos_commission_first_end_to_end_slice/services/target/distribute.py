"""Split a parent target over children by equal, weighted, historical or manual method.

Requirements: FR-SAP-0002
"""
from decimal import Decimal

from dateutil.relativedelta import relativedelta

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import (
    CalcError, IncentiveRefusal,
)
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc import distribute as calc_distribute
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.calc import money

# the length of a calendar period type in months; the other types are counted in days
MONTHS_OF_PERIOD = {'month': 1, 'quarter': 3, 'fiscal_year': 12}


def previous_period(target) -> tuple:
    """The same-length period that ends the day before the target starts.

    Requirements: FR-SAP-0002
    """
    months = MONTHS_OF_PERIOD.get(target.period_type)
    if months:
        return target.date_from - relativedelta(months=months), target.date_from - relativedelta(days=1)
    length = (target.date_to - target.date_from).days + 1
    return target.date_from - relativedelta(days=length), target.date_from - relativedelta(days=1)


def historical_weights(parent, employees) -> list:
    """The actuals each employee reached on the published targets of the previous same-length period.

    Requirements: FR-SAP-0002
    """
    date_from, date_to = previous_period(parent)
    rows = parent.env['incentive.target.assignment']._read_group(
        [('assignee_type', '=', 'employee'), ('employee_id', 'in', employees.ids),
         ('measure', '=', parent.measure), ('target_id.state', '=', 'published'), ('target_id.company_id', '=', parent.company_id.id),
         ('target_id.date_from', '>=', date_from), ('target_id.date_to', '<=', date_to)],
        ['employee_id'], ['actual_amount:sum'])
    actual = {employee.id: total for employee, total in rows}
    return [money.to_decimal(actual.get(employee.id) or 0.0) for employee in employees]


def split(parent, method: str, lines) -> list:
    """The child values (floats, one per line) that add up to the parent value.

    Requirements: FR-SAP-0002

    ``lines`` are the wizard lines (employee_id, weight, value). Raises IncentiveRefusal codes
    'no_lines', 'manual_difference' and 'no_weight'.
    """
    env = parent.env
    if parent.state == 'superseded':
        raise IncentiveRefusal(env._("Only the current version of a target can be distributed."), 'not_current')
    if parent.env['incentive.target'].search_count([('parent_id', '=', parent.id)], limit=1):
        raise IncentiveRefusal(env._("This target is already distributed: its child targets add up to it."),
                               'already_distributed')
    if not lines:
        raise IncentiveRefusal(env._("Add at least one employee to distribute to."), 'no_lines')
    total = money.to_decimal(parent.target_amount)
    rounding = money.to_decimal(parent.currency_id.rounding)
    if method == 'manual':
        values = [money.to_decimal(line.value) for line in lines]
        difference = total - sum(values, Decimal('0'))
        if difference:
            raise IncentiveRefusal(env._(
                "The values add up to %(sum)s but the target is %(total)s: the difference is %(difference)s.",
                sum=_amount(sum(values, Decimal('0')), parent.currency_id), total=_amount(total, parent.currency_id), difference=_amount(abs(difference), parent.currency_id)),
                'manual_difference')
        return [float(value) for value in values]
    if method == 'equal':
        weights = [Decimal('1')] * len(lines)
    elif method == 'weighted':
        weights = [money.to_decimal(line.weight) for line in lines]
    else:
        weights = historical_weights(parent, lines.employee_id)
    try:
        return [float(part) for part in calc_distribute.distribute(total, weights, rounding)]
    except CalcError:
        raise IncentiveRefusal(env._("The weights must add up to more than zero."), 'no_weight') from None


def _amount(value: Decimal, currency) -> str:
    return '%.*f' % (currency.decimal_places, value)


def child_values(parent, employee, value: float) -> dict:
    """The values of the draft child target of one employee.

    Requirements: FR-SAP-0002
    """
    values = {
        'name': "%s – %s" % (parent.name, employee.name), 'company_id': parent.company_id.id,
        'level': 'employee', 'employee_id': employee.id, 'parent_id': parent.id, 'measure': parent.measure,
        'period_type': parent.period_type, 'date_from': parent.date_from, 'date_to': parent.date_to,
        'target_amount': value, 'currency_id': parent.currency_id.id, 'plan_id': parent.plan_id.id,
        'pos_config_id': parent.pos_config_id.id, 'team_id': parent.team_id.id, 'region_id': parent.region_id.id,
    }
    return values


def distribute(parent, method: str, lines) -> "incentive.target":
    """Create one draft child target per line; the child values add up to the parent value.

    Requirements: FR-SAP-0002
    """
    values = split(parent, method, lines)
    return parent.env['incentive.target'].create([
        child_values(parent, line.employee_id, value) for line, value in zip(lines, values)])

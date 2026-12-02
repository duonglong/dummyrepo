"""The attribution gap list: orders of a period that have no attributable employee, session or store.

Requirements: FR-SAP-0025
"""
from datetime import datetime, time, timedelta

import pytz

POS_STATES = ('paid', 'done')


def gaps(env, period) -> list:
    """Return the rows ``{res_model, res_id, reason, name}`` of the orders of an open ``period`` with no credit.

    Requirements: FR-SAP-0025

    One row per missing piece: 'no employee', 'no session' or 'no store' for a POS order, 'no employee' for a
    sales order without a salesperson that has an employee. A supervisor who is no manager or
    administrator is listed the POS orders of their own stores only. An order whose credit was captured or assigned
    through an approved change is not listed. A period that is not open lists nothing.
    """
    if period.state != 'open':
        return []
    start, end = _utc_bounds(period)
    rows = []
    own_stores_only = _own_stores_only(env.user)
    pos_domain = [('company_id', '=', period.company_id.id), ('state', 'in', POS_STATES),
                  ('date_order', '>=', start), ('date_order', '<', end)]
    if own_stores_only:
        pos_domain.append(('config_id', 'in', env.user.incentive_pos_config_ids.ids))
    for field, reason in (('employee_id', env._('no employee')), ('session_id', env._('no session')),
                          ('config_id', env._('no store'))):
        orders = env['pos.order'].search(pos_domain + [(field, '=', False)])
        if field == 'employee_id':
            orders -= _credited(orders)
        rows += _rows(orders, reason)
    if own_stores_only:
        return rows
    sales = env['sale.order'].search([
        ('company_id', '=', period.company_id.id), ('state', '!=', 'cancel'),
        ('date_order', '>=', start), ('date_order', '<', end),
        '|', ('user_id', '=', False),
        '&', ('user_id.incentive_employee_id', '=', False), ('user_id.employee_ids', '=', False)])
    return rows + _rows(sales - _credited(sales), env._('no employee'))


def _own_stores_only(user) -> bool:
    """A supervisor who is neither a sales manager nor an administrator sees the orders of their own stores only."""
    prefix = 'sales_and_pos_commission_first_end_to_end_slice.group_incentive_'
    return user.has_group(prefix + 'supervisor') and not (
        user.has_group(prefix + 'sales_manager') or user.has_group(prefix + 'admin'))


def _rows(orders, reason: str) -> list:
    return [{'res_model': order._name, 'res_id': order.id, 'reason': reason, 'name': order.display_name}
            for order in orders]


def _credited(orders):
    """The orders among ``orders`` that have captured credit (read as stored, whatever the caller may see)."""
    if not orders:
        return orders
    # sudo: only which orders have credit is read, so a caller who sees part of the credit does not list them.
    ids = set(orders.env['incentive.attribution'].sudo().search_fetch(
        [('state', '=', 'captured'), ('source_model', '=', orders._name), ('source_id', 'in', orders.ids)],
        ['source_id']).mapped('source_id'))
    return orders.browse(ids)


def _utc_bounds(period):
    """The period's first and last-day-after as naive UTC datetimes, midnight in the company's timezone."""
    zone = pytz.timezone(period.company_id.partner_id.tz or 'UTC')

    def utc_midnight(day):
        return zone.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
    return utc_midnight(period.date_from), utc_midnight(period.date_to + timedelta(days=1))

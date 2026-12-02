"""Capture of the credit of a sale or POS order by the plan's precedence.

Requirements: FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, FR-SAP-0024, FR-SAP-072, BR-SAP-0003
"""
from collections import namedtuple
from decimal import Decimal

from odoo.exceptions import ValidationError

from ..base.exceptions import SplitError
from ..calc import split
from ..calc.types import Share

# Context value that lets the capture service store captured credit. An object compared with ``is`` cannot be
# sent by a client, unlike a plain key such as ``True``.
CAPTURE_SENTINEL = object()
CAPTURE_CONTEXT_KEY = 'incentive_attribution_capture'
POS_MILESTONE = 'pos_paid'

# One person's credit before it is stored: ``line_id`` 0 is the whole order, that is the lines that have no
# credit row of their own.
Credit = namedtuple('Credit', 'line_id employee role_code percent origin')


def capture(env, record, version):
    """Store and return the credit of ``record`` (a sales or POS order) under plan version ``version``.

    Requirements: FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, FR-SAP-0024, FR-SAP-0034, BR-SAP-0003

    The sources of the version's credit order are walked until every line of the order has credit; explicit
    participants are checked against the plan's roles and cap. A line the linked record counts earns nothing here.
    Capturing again returns the stored credit.
    """
    Attribution = env['incentive.attribution']
    existing = Attribution.search(_source_domain(record) + [('version_id', '=', version.id), ('state', '=', 'captured')])
    if existing:
        return existing
    lines = _order_lines(record)
    owned = lines - _lines_counted_on_the_other_record(env, record, version)
    if lines and not owned:
        return Attribution
    credits = []
    for step in version.precedence_ids.sorted('sequence'):
        credits += _STEPS.get(step.source, _no_credit)(env, record, version)
        if _covers_every_line(credits, lines):
            break
    credits = _on_owned_lines(credits, lines, owned)
    config = record.config_id if record._name == 'pos.order' else env['pos.config']
    roles = {role.code: role for role in env['incentive.attribution.role'].search(
        [('code', 'in', list({credit.role_code for credit in credits}))])}
    return Attribution.with_context(**{CAPTURE_CONTEXT_KEY: CAPTURE_SENTINEL}).create([{
        'company_id': record.company_id.id, 'state': 'captured', 'version_id': version.id,
        'source_model': record._name, 'source_id': record.id, 'line_id': credit.line_id,
        'employee_id': credit.employee.id, 'pos_config_id': config.id, 'origin': credit.origin,
        'role_id': roles[credit.role_code].id, 'share_percent': float(credit.percent),
    } for credit in credits])


def _source_domain(record):
    return [('source_model', '=', record._name), ('source_id', '=', record.id)]


def _order_lines(record):
    """The lines of a sales or POS order that can earn."""
    if record._name == 'pos.order':
        return record.lines
    return record.order_line.filtered(lambda line: not line.display_type)


def _lines_counted_on_the_other_record(env, record, version):
    """Return the lines of ``record`` that the linked POS or sales order counts, as the plan's milestone says.

    Requirements: FR-SAP-0024
    """
    if record._name == 'pos.order':
        return record.lines.filtered('sale_order_origin_id') if version.milestone != POS_MILESTONE else record.lines[:0]
    if version.milestone != POS_MILESTONE:
        return record.order_line[:0]
    settled = env['pos.order.line'].search([('sale_order_origin_id', '=', record.id)]).sale_order_line_id
    return _order_lines(record) & settled


def _covers_every_line(credits, lines):
    """Tell whether the credits reach every line: one for the whole order, or one set of rows per line."""
    return any(not credit.line_id for credit in credits) or set(lines.ids) <= {credit.line_id for credit in credits}


def _on_owned_lines(credits, lines, owned):
    """Limit ``credits`` to the lines this record owns.

    Nothing changes when the record owns all its lines. Otherwise the credit of the whole order is spelled out
    per owned line that has no credit row of its own, and the rows of a line the other record counts are dropped.
    """
    if owned == lines:
        return credits
    own_rows = {credit.line_id for credit in credits if credit.line_id}
    result = [credit for credit in credits if credit.line_id in owned.ids]
    for credit in credits:
        if not credit.line_id:
            result += [credit._replace(line_id=line.id) for line in owned if line.id not in own_rows]
    return result


def _explicit(env, record, version):
    """Credit from the participants entered on a sales order (and on its lines when the plan splits by line).

    Requirements: FR-SAP-0021, FR-SAP-0022, BR-SAP-0003
    """
    if record._name != 'sale.order':
        return []
    groups = {0: record.incentive_participant_ids}
    if version.line_level_split:
        groups.update({line.id: line.incentive_participant_ids for line in record.order_line})
    credits = []
    for line_id, rows in groups.items():
        _check_split(env, rows, version)
        credits += [Credit(line_id, row.employee_id, row.role_id.code, Decimal(str(row.share_percent)), 'explicit')
                    for row in rows]
    return credits


def _check_split(env, rows, version):
    """Refuse rows whose roles the plan does not allow or whose total passes the plan's cap."""
    allowed = version.allowed_role_ids or env['incentive.attribution.role'].search([])
    try:
        split.allocate(
            [Share(row.employee_id.id, row.role_id.name, Decimal(str(row.share_percent))) for row in rows],
            Decimal(str(version.split_cap_percent)), set(allowed.mapped('name')))
    except SplitError as error:
        raise ValidationError(str(error)) from error


def _salesperson(env, record, version):
    """Credit the salesperson of a sales order in place now (the login's incentive employee, else its employee)."""
    if record._name != 'sale.order':
        return []
    user = record.user_id
    employee = user.incentive_employee_id or user.employee_id[:1]
    return [Credit(0, employee, 'deal_owner', Decimal('100'), 'salesperson')] if employee else []


def _cashier(env, record, version):
    """Credit the cashier of a POS order."""
    if record._name != 'pos.order' or not record.employee_id:
        return []
    return [Credit(0, record.employee_id, 'pos_cashier', Decimal('100'), 'cashier')]


def _store_default(env, record, version):
    """Credit the active default employee of the store of a POS order in full; a sales order has no store.

    Requirements: FR-SAP-072
    """
    if record._name != 'pos.order':
        return []
    # sudo: a user of the incentive groups may not read the store; only its default employee is read.
    employee = record.session_id.config_id.sudo().incentive_default_employee_id
    if not employee.active:
        return []
    return [Credit(0, employee, 'store_team', Decimal('100'), 'store_default')]


def _no_credit(env, record, version):
    """A source this build cannot resolve credits nobody."""
    return []


_STEPS = {
    'explicit': _explicit,
    'salesperson': _salesperson,
    'cashier': _cashier,
    'store_default': _store_default,
}

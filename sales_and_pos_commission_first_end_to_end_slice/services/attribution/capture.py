"""Capture of the credit of a sale or POS order by the plan's precedence.

Requirements: FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, FR-SAP-0024, BR-SAP-0003
"""
from collections import namedtuple
from decimal import Decimal

from odoo.exceptions import ValidationError

from ..base.exceptions import SplitError
from ..calc import split
from ..calc.types import Share

CAPTURE_CONTEXT_KEY = 'incentive_attribution_capture'
POS_MILESTONE = 'pos_paid'

# One person's credit before it is stored: ``line_id`` 0 is the whole order.
Credit = namedtuple('Credit', 'line_id employee role_code percent origin')


def capture(env, record, version):
    """Store and return the credit of ``record`` (a sales or POS order) under plan version ``version``.

    Requirements: FR-SAP-0020, FR-SAP-0021, FR-SAP-0022, FR-SAP-0024, FR-SAP-0034, BR-SAP-0003

    The first source of the version's credit order that yields a person decides; explicit participants
    are checked against the plan's roles and cap. Capturing again returns the stored credit.
    """
    Attribution = env['incentive.attribution']
    existing = Attribution.search(_source_domain(record) + [('version_id', '=', version.id), ('state', '=', 'captured')])
    if existing:
        return existing
    if _counted_on_the_other_record(env, record, version):
        return Attribution
    credits = []
    for step in version.precedence_ids.sorted('sequence'):
        step_credits = _STEPS.get(step.source, _no_credit)
        credits = step_credits(env, record, version)
        if credits:
            break
    config = record.config_id if record._name == 'pos.order' else env['pos.config']
    return Attribution.with_context(**{CAPTURE_CONTEXT_KEY: True}).create([{
        'company_id': record.company_id.id, 'state': 'captured', 'version_id': version.id,
        'source_model': record._name, 'source_id': record.id, 'line_id': credit.line_id,
        'order_id': record.id if record._name == 'sale.order' else False,
        'order_line_id': credit.line_id if record._name == 'sale.order' and credit.line_id else False,
        'employee_id': credit.employee.id, 'pos_config_id': config.id, 'origin': credit.origin,
        'role_id': _role(env, credit.role_code).id, 'share_percent': float(credit.percent),
    } for credit in credits])


def _source_domain(record):
    return [('source_model', '=', record._name), ('source_id', '=', record.id)]


def _role(env, code):
    return env['incentive.attribution.role'].search([('code', '=', code)], limit=1)


def _counted_on_the_other_record(env, record, version):
    """Tell whether the linked POS or sales order is the source the plan's milestone names.

    Requirements: FR-SAP-0024
    """
    if record._name == 'pos.order':
        lines = record.lines
        return bool(lines) and all(lines.mapped('sale_order_origin_id')) and version.milestone != POS_MILESTONE
    settled = env['pos.order.line'].search([('sale_order_origin_id', '=', record.id)]).sale_order_line_id
    lines = record.order_line.filtered(lambda line: not line.display_type)
    return bool(lines) and lines <= settled and version.milestone == POS_MILESTONE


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


def _no_credit(env, record, version):
    """A source this build cannot resolve (the store default employee) credits nobody."""
    return []


_STEPS = {
    'explicit': _explicit,
    'salesperson': _salesperson,
    'cashier': _cashier,
}

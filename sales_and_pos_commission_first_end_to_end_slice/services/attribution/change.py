"""Change of the credit of an order after capture: request, manager sign-off, refusal.

Requirements: FR-SAP-0023, BR-SAP-0003, BR-SAP-0004
"""
from decimal import Decimal

import pytz

from odoo import Command, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from ..base import approval, audit
from ..base.exceptions import IncentiveRefusal, SplitError
from ..base.scope import is_manager_of
from ..calc import split
from ..calc.types import Share
from .capture import CAPTURE_CONTEXT_KEY, CAPTURE_SENTINEL

# Context values only this process holds: a client can send a key, never these objects.
CHANGE_CONTEXT_KEY = 'incentive_attribution_change_service'
CHANGE_SENTINEL = object()
ADJUSTMENT_CONTEXT_KEY = 'incentive_attribution_adjustment'
ADJUSTMENT_SENTINEL = object()
ADJUSTMENT_REASON = 'ATTRIBUTION_CHANGE'
APPROVAL_KIND = 'credit_change'


def request(env, record, participants: list, reason: str, adjustment: bool = False):
    """Create the pending change that asks to credit ``record`` to ``participants``; the credit stays as captured.

    Requirements: FR-SAP-0023, BR-SAP-0003

    ``participants`` are dicts ``{employee_id, role_id, share_percent}``. The requester is the calling user.
    A source of a locked period is refused unless ``adjustment`` raises the change as an ATTRIBUTION_CHANGE
    adjustment; the adjustment record itself comes with a later task, so that change cannot be approved here.
    """
    values = {
        'source_model': record._name, 'source_id': record.id, 'reason': reason,
        'line_ids': [Command.create({
            'employee_id': part['employee_id'], 'role_id': part['role_id'],
            'new_share_percent': part['share_percent']}) for part in participants],
    }
    context = {}
    if adjustment:
        values.update(is_adjustment=True, reason_code_id=env.ref(
            'sales_and_pos_commission_first_end_to_end_slice.reason_attribution_change').id)
        context[ADJUSTMENT_CONTEXT_KEY] = ADJUSTMENT_SENTINEL
    return env['incentive.attribution.change'].with_context(**context).create(values)


def source_of(env, source_model: str, source_id: int):
    """Return the order ``source_id`` of ``source_model`` as a record read for this check only, else raise.

    Requirements: FR-SAP-0023

    The order must exist, belong to a company of the user and be one this user may ask a change for: one they can
    read natively, one that credits them or a person they manage, or a POS order of a store they supervise.
    """
    if source_model not in ('sale.order', 'pos.order'):
        raise ValidationError(env._('Choose the order whose credit changes.'))
    # sudo: a requester may hold no native sales or POS right; the order is only checked and its date, company
    # and store read here, and the user's own right to ask for the change is decided right below.
    source = env[source_model].sudo().browse(source_id).exists()
    if not source or source.company_id not in env.user.company_ids:
        raise ValidationError(env._('Choose the order whose credit changes.'))
    if not _may_request(env, source):
        raise AccessError(env._('You may not ask for a credit change on this order.'))
    return source


def _may_request(env, source) -> bool:
    user = env.user
    if source._name == 'pos.order' and own_stores_only(user):
        return source.config_id in user.incentive_pos_config_ids
    if source.with_user(user).has_access('read'):
        return True
    if source._name == 'pos.order' and source.config_id in user.incentive_pos_config_ids:
        return True
    own = user.incentive_employee_id | user.employee_ids
    credited = captured_rows(env, source._name, source.id).employee_id
    return bool(credited & own) or any(is_manager_of(user, employee) for employee in credited)


def own_stores_only(user) -> bool:
    """A supervisor who is neither a sales manager nor an administrator works the orders of their own stores only."""
    prefix = 'sales_and_pos_commission_first_end_to_end_slice.group_incentive_'
    return user.has_group(prefix + 'supervisor') and not (
        user.has_group(prefix + 'sales_manager') or user.has_group(prefix + 'admin'))


def source_period_state(record):
    """Return the state of the company period holding the day of ``record``, or None when there is none."""
    zone = pytz.timezone(record.company_id.partner_id.tz or 'UTC')
    day = pytz.utc.localize(record.date_order).astimezone(zone).date()
    # sudo: a requester may hold no right on periods; only the state of the period of the day is read.
    period = record.env['incentive.period'].sudo().search([
        ('company_id', '=', record.company_id.id), ('date_from', '<=', day), ('date_to', '>=', day)], limit=1)
    return period.state or None


def captured_rows(env, source_model, source_id):
    """The captured credit rows of a source, as stored."""
    # sudo: a requester or approver sees the whole credit of the order, not only the rows their rules show;
    # the rows are only read here, every change goes through the caller's own rights.
    return env['incentive.attribution'].sudo().search([
        ('state', '=', 'captured'), ('source_model', '=', source_model), ('source_id', '=', source_id)],
        order='version_id, line_id, id')


def credit_groups(rows):
    """Group captured rows by (plan version, line): each group is one full set of participants."""
    groups = {}
    for row in rows:
        key = (row.version_id.id, row.line_id)
        groups[key] = groups.get(key, rows.browse()) | row
    return groups


def check_split(env, shares: list, version) -> None:
    """Refuse ``shares`` ((employee, role, percent) tuples) that break the roles or the cap of ``version``.

    Requirements: BR-SAP-0003, NFR-SAP-0008
    """
    # sudo: a requester may hold no right on plan versions; only the plan's cap and allowed roles are read.
    version = version.sudo()
    allowed = version.allowed_role_ids or env['incentive.attribution.role'].sudo().search([])  # sudo: role names only
    cap = Decimal(str(version.split_cap_percent)) if version else Decimal('100')
    try:
        split.allocate(
            [Share(employee.id, role.name, Decimal(str(percent))) for employee, role, percent in shares],
            cap, set(allowed.mapped('name')))
    except SplitError as error:
        raise ValidationError(str(error)) from error


def check_change_split(change) -> None:
    """Check the new shares of ``change`` against the plan version of every credit group of its source."""
    env = change.env
    shares = [(line.employee_id, line.role_id, line.new_share_percent) for line in change.line_ids
              if line.new_share_percent > 0]
    versions = env['incentive.plan.version'].browse(
        {version for version, _line in credit_groups(
            captured_rows(env, change.source_model, change.source_id))} - {False})
    for version in versions or [env['incentive.plan.version']]:
        check_split(env, shares, version)


def approve(change, user):
    """Apply a pending change after the sign-off of ``user``: manager of the people affected, not an author.

    Requirements: FR-SAP-0023, BR-SAP-0003, BR-SAP-0004

    Raises IncentiveRefusal 'self_approval' or 'no_right' (see approval.check_can_approve), 'not_pending',
    'adjustment_route' for a change raised on a locked period. The new shares are checked again against the
    plan's cap and roles; one audit event holds the old and new credit, requester, approver and time.
    """
    change = _decidable(change, user)
    _check_period_open(change)
    check_change_split(change)
    old = _captured_participants(change)
    _apply(change)
    now = fields.Datetime.now()
    change.with_context(**{CHANGE_CONTEXT_KEY: CHANGE_SENTINEL}).write({
        'state': 'approved', 'approver_id': user.id, 'decided_on': now})
    audit.log(change.env, 'attribution_changed', change, old={'participants': old}, new={
        'participants': _participants(change, 'new_share_percent'), 'decision': 'approved',
        'requester': change.requester_id.name, 'approver': user.name, 'decided_on': fields.Datetime.to_string(now),
        'reason': change.reason}, note=change.reason)
    return change


def refuse(change, user, note: str):
    """Refuse a pending change; the credit stays as captured and the refusal is logged with its reason.

    Requirements: FR-SAP-0023, BR-SAP-0004
    """
    if not (note or '').strip():
        raise UserError(change.env._('Give the reason for refusing this change.'))
    change = _decidable(change, user)
    now = fields.Datetime.now()
    change.with_context(**{CHANGE_CONTEXT_KEY: CHANGE_SENTINEL}).write({
        'state': 'refused', 'approver_id': user.id, 'decided_on': now, 'decision_note': note})
    audit.log(change.env, 'attribution_changed', change, old={'participants': _captured_participants(change)},
              new={'decision': 'refused', 'requester': change.requester_id.name, 'approver': user.name,
                   'decided_on': fields.Datetime.to_string(now), 'reason': change.reason}, note=note)
    return change


def _check_period_open(change) -> None:
    """Refuse to apply a change once the period of its order was locked after the request."""
    # sudo: the approver may hold no native sales or POS right; only the date, company and period state are read.
    source = change.env[change.source_model].sudo().browse(change.source_id).exists()
    if source and source_period_state(source) == 'locked':
        raise IncentiveRefusal(change.env._(
            'The period of this order is locked. Raise the change as an adjustment with the reason code %s.',
            ADJUSTMENT_REASON), 'period_locked')


def _captured_participants(change) -> list:
    """The credit now captured on the source, every (plan version, line) group, before it is superseded."""
    rows = captured_rows(change.env, change.source_model, change.source_id)
    return [{'employee_id': row.employee_id.id, 'employee': row.employee_id.name, 'role': row.role_id.name,
             'share_percent': row.share_percent, 'version_id': row.version_id.id, 'line_id': row.line_id}
            for row in rows]


def _decidable(change, user):
    """Return ``change`` in the environment of ``user`` when ``user`` may decide it, else raise a refusal."""
    change = change.with_user(user)
    change.ensure_one()
    env = change.env
    try:
        change.check_access('read')
    except AccessError as error:
        raise IncentiveRefusal(env._('You have no right to approve this item.'), 'no_right') from error
    # Two approvals of the same change wait here for each other; the second one then sees it decided.
    env.cr.execute('SELECT 1 FROM incentive_attribution_change WHERE id = %s FOR UPDATE', [change.id])
    change.invalidate_recordset(['state'])
    if change.state != 'pending':
        raise IncentiveRefusal(env._('This change was decided already.'), 'not_pending')
    approval.check_can_approve(change, user, APPROVAL_KIND)
    own = user.incentive_employee_id | user.employee_ids
    for employee in change.line_ids.employee_id:
        if employee in own:
            raise IncentiveRefusal(env._('You cannot approve an item you authored or that pays you.'), 'self_approval')
        if not is_manager_of(user, employee):
            raise IncentiveRefusal(env._('You have no right to approve this item.'), 'no_right')
    try:
        change.check_access('write')
    except AccessError as error:
        raise IncentiveRefusal(env._('You have no right to approve this item.'), 'no_right') from error
    if change.is_adjustment:
        raise IncentiveRefusal(env._(
            'A change in a locked period goes through an %s adjustment.', ADJUSTMENT_REASON), 'adjustment_route')
    return change


def _participants(change, share_field: str) -> list:
    return [{'employee_id': line.employee_id.id, 'employee': line.employee_id.name, 'role': line.role_id.name,
             'share_percent': line[share_field]} for line in change.line_ids if line[share_field] > 0]


def _apply(change) -> None:
    """Store the new shares on every credit group of the source: update, remove, add rows."""
    env = change.env
    desired = {(line.employee_id.id, line.role_id.id): line.new_share_percent
               for line in change.line_ids if line.new_share_percent > 0}
    rows = captured_rows(env, change.source_model, change.source_id)
    groups = credit_groups(rows)
    attribution = env['incentive.attribution']
    config = env['pos.config'].browse(rows.pos_config_id.ids[:1] or change.pos_config_id.ids)
    for (version_id, line_id) in groups or [(False, 0)]:
        # The credit is captured, so the model's own write and unlink refuse it; this is the one
        # sanctioned edit, after the manager's sign-off, run under the approver's own rules.
        current = attribution.browse(groups.get((version_id, line_id), rows.browse()).ids)
        kept = set()
        for row in current:
            key = (row.employee_id.id, row.role_id.id)
            if key in desired:
                kept.add(key)
                if row.share_percent != desired[key]:
                    models.BaseModel.write(row, {'share_percent': desired[key]})
            else:
                models.BaseModel.unlink(row)
        attribution.with_context(**{CAPTURE_CONTEXT_KEY: CAPTURE_SENTINEL}).create([{
            'company_id': change.company_id.id, 'state': 'captured', 'version_id': version_id,
            'source_model': change.source_model, 'source_id': change.source_id, 'line_id': line_id,
            'employee_id': employee_id, 'role_id': role_id, 'share_percent': share,
            'pos_config_id': config.id, 'origin': 'explicit',
        } for (employee_id, role_id), share in desired.items() if (employee_id, role_id) not in kept])

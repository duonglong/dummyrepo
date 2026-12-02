"""Publish a target as a read-only version and revise it with a reason.

Requirements: FR-SAP-0004
"""
from odoo import fields

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

# the service passes this key with this token; a client cannot build the token, so nobody else may write the version fields
TARGET_SERVICE_CONTEXT_KEY = 'incentive_target_service'
TARGET_SERVICE_TOKEN = object()


def publish(target: "incentive.target") -> "incentive.target":
    """Publish a draft target: store its version number, approver and time and make it read-only.

    Requirements: FR-SAP-0004

    A revision cannot be published without its reason. Publishing a revision supersedes the
    version it replaces. Raises IncentiveRefusal codes 'not_draft' and 'reason_required'.
    """
    env = target.env
    service_env = target.with_context(**{TARGET_SERVICE_CONTEXT_KEY: TARGET_SERVICE_TOKEN})
    for record in service_env:
        if record.state != 'draft':
            raise IncentiveRefusal(env._("Only a draft target can be published."), 'not_draft')
        previous = record.previous_version_id
        if previous and not record.revision_reason:
            raise IncentiveRefusal(env._("A revision needs a reason before it is published."), 'reason_required')
        record.write({
            'state': 'published',
            'version_no': previous.version_no + 1 if previous else 1,
            'approver_id': env.user.id,
            'published_at': fields.Datetime.now(),
        })
        previous.write({'state': 'superseded'})
        audit.log(env, 'target_changed', record, old={'state': 'draft'},
                  new={'state': 'published', 'version_no': record.version_no}, note=record.revision_reason or '')
    return target


def revise(target: "incentive.target", new_value: float, effective_date, reason: str) -> dict:
    """Create the next draft version of a published target with a new value.

    Requirements: FR-SAP-0004

    The reason and the effective date are required; the published version stays read-only.
    Returns the old and new value and an attainment impact placeholder (filled by the
    attainment task). Raises IncentiveRefusal codes 'not_published', 'reason_required',
    'date_required' and 'already_revised'.
    """
    env = target.env
    target.ensure_one()
    if target.state != 'published':
        raise IncentiveRefusal(env._("Only the current published version can be revised."), 'not_published')
    if not (reason or '').strip():
        raise IncentiveRefusal(env._("A revision needs a reason."), 'reason_required')
    if not effective_date:
        raise IncentiveRefusal(env._("A revision needs an effective date."), 'date_required')
    if target.with_context(active_test=False).search_count([('previous_version_id', '=', target.id)]):
        raise IncentiveRefusal(env._("This version already has a revision."), 'already_revised')
    revision = target.with_context(**{TARGET_SERVICE_CONTEXT_KEY: TARGET_SERVICE_TOKEN}).copy({
        'name': target.name,
        'target_amount': new_value,
        'previous_version_id': target.id,
        'version_no': target.version_no + 1,
        'revision_reason': reason.strip(),
        'effective_date': effective_date,
    })
    audit.log(env, 'target_changed', revision, old={'target_amount': target.target_amount},
              new={'target_amount': new_value, 'effective_date': str(effective_date)}, note=reason.strip())
    return {'revision': revision, 'old_value': target.target_amount, 'new_value': new_value,
            'attainment_impact': None}

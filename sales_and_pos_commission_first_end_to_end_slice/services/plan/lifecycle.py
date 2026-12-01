from odoo import api, fields

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.approval import check_can_approve
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

FROZEN_STATES = ('approved', 'scheduled', 'active', 'suspended', 'expired', 'archived')

# state -> the states a version may move to next
TRANSITIONS = {
    'draft': ('testing', 'archived'),
    'testing': ('draft', 'approved'),
    'approved': ('scheduled', 'archived'),
    'scheduled': ('active',),
    'active': ('suspended', 'expired'),
    'suspended': ('active', 'expired'),
    'expired': ('archived',),
    'archived': (),
}


class TermsEditorRecorder:
    """Mixin of the models whose lines are terms of a plan version: records who created, changed or deleted them.

    Requirements: FR-SAP-0011

    Each person who changes a line becomes an editor of the version it counts against and
    can no longer approve it. The superuser (cron, install) is not recorded.
    """
    _terms_version_path = 'version_id'

    def _editor_versions(self):
        """The versions these lines count against."""
        return self.mapped(self._terms_version_path)

    @api.model_create_multi
    def create(self, vals_list):
        """Record the creator as an editor of the versions of the new lines.

        Requirements: FR-SAP-0011
        """
        records = super().create(vals_list)
        records._editor_versions()._add_terms_editors(self.env.user)
        return records

    def write(self, vals):
        """Record the writer as an editor of the versions the lines counted against before and after.

        Requirements: FR-SAP-0011
        """
        versions = self._editor_versions()
        result = super().write(vals)
        (versions | self._editor_versions())._add_terms_editors(self.env.user)
        return result

    def unlink(self):
        """Record the person who deletes lines as an editor of their versions.

        Requirements: FR-SAP-0011
        """
        versions = self._editor_versions()
        result = super().unlink()
        versions._add_terms_editors(self.env.user)
        return result


class FrozenTermsGuard(TermsEditorRecorder):
    """Mixin of the models that hold the terms of a plan version (rules, tiers, conditions, precedence).

    Requirements: FR-SAP-0010, BR-SAP-0007

    A subclass names the path from its record to the owning version in ``_terms_version_path``;
    every create, write and delete is refused while that version is approved or later.
    """

    def _terms_versions_of_vals(self, vals_list):
        head, _dot, tail = self._terms_version_path.partition('.')
        ids = {vals[head] for vals in vals_list if vals.get(head)}
        records = self.env[self._fields[head].comodel_name].browse(ids)
        return records.mapped(tail) if tail else records

    @api.model_create_multi
    def create(self, vals_list):
        """Refuse new terms on a frozen version.

        Requirements: FR-SAP-0010, BR-SAP-0007
        """
        ensure_terms_editable(self._terms_versions_of_vals(vals_list))
        return super().create(vals_list)

    def write(self, vals):
        """Refuse a change of terms on a frozen version, also when the record moves to another version.

        Requirements: FR-SAP-0010, BR-SAP-0007
        """
        ensure_terms_editable(self.mapped(self._terms_version_path) | self._terms_versions_of_vals([vals]))
        return super().write(vals)

    def unlink(self):
        """Refuse the deletion of terms of a frozen version.

        Requirements: FR-SAP-0010, BR-SAP-0007
        """
        ensure_terms_editable(self.mapped(self._terms_version_path))
        return super().unlink()


def ensure_terms_editable(versions: "incentive.plan.version") -> None:
    """Refuse a change when any of ``versions`` is approved or later.

    Requirements: FR-SAP-0010, BR-SAP-0007

    Raises IncentiveRefusal code 'version_immutable'.
    """
    if versions.filtered(lambda version: version.state in FROZEN_STATES):
        raise IncentiveRefusal(
            versions.env._("Approved versions cannot change. Create a new version instead."), 'version_immutable')


def check_transition(version: "incentive.plan.version", target: str) -> None:
    """Refuse a move of ``version`` to ``target`` that the lifecycle does not allow.

    Requirements: FR-SAP-0010

    Raises IncentiveRefusal code 'invalid_transition'.
    """
    if target not in TRANSITIONS[version.state]:
        labels = dict(version._fields['state']._description_selection(version.env))
        raise IncentiveRefusal(version.env._(
            "A version cannot move from %(old)s to %(new)s.",
            old=labels[version.state], new=labels[target]), 'invalid_transition')


def advance(version: "incentive.plan.version", target: str) -> None:
    """Move ``version`` to ``target`` and write the audit event.

    Requirements: FR-SAP-0010, FR-SAP-0066

    The caller needs the right to write the version.
    """
    version.check_access('write')
    check_transition(version, target)
    old_state = version.state
    version._apply_state({'state': target})
    audit.log(version.env, 'plan_changed', version, old={'state': old_state}, new={'state': target})


def approve(version: "incentive.plan.version") -> None:
    """Approve a version in testing: second person only, flagged retroactive when it starts before today.

    Requirements: FR-SAP-0011, FR-SAP-0066, BR-SAP-0004

    Refused to the author and to anyone who changed the terms. The rights are judged before anything else is read. The write itself is elevated
    because a reviewer may read plan versions but not edit them; it carries the state,
    approver, time and retroactive flag only, after the checks passed.
    """
    env = version.env
    # reading the record to judge the right must not need the right being judged
    subject = version.sudo()
    check_can_approve(subject, env.user, 'plan_version')
    if subject.author_id == env.user:
        raise IncentiveRefusal(env._('You cannot approve a version you authored.'), 'self_approval')
    if env.user in subject.terms_editor_ids:
        raise IncentiveRefusal(env._('You cannot approve a version whose terms you changed.'), 'self_approval')
    check_transition(subject, 'approved')
    today = fields.Date.context_today(version)
    starts_in_the_past = bool(subject.date_start and subject.date_start < today)
    plan_is_live = bool(subject.plan_id.version_ids.filtered(lambda other: other.state == 'active'))
    subject._apply_state({
        'state': 'approved',
        'approver_id': env.user.id,
        'approved_at': fields.Datetime.now(),
        'is_retroactive': starts_in_the_past and plan_is_live,
    })
    audit.log(env, 'plan_version_approved', subject, old={'state': 'testing'}, new={'state': 'approved'})


def activate_due(env: "api.Environment", today) -> None:
    """Expire active versions past their end date, then activate scheduled versions that start by ``today``.

    Requirements: FR-SAP-0010

    The version that was active on the same plan expires when its successor starts.
    """
    versions = env['incentive.plan.version']
    for ended in versions.search([('state', '=', 'active'), ('date_end', '<', today)]):
        advance(ended, 'expired')
    for due in versions.search([('state', '=', 'scheduled'), ('date_start', '<=', today)], order='date_start, id'):
        for previous in due.plan_id.version_ids.filtered(lambda other: other.state == 'active'):
            advance(previous, 'expired')
        advance(due, 'active')


def drop_empty_many2many(records: "models.BaseModel", vals_list: list) -> list:
    """Remove from copied values the many2many links that are empty.

    Requirements: FR-SAP-0010

    Writing even an empty link set needs read access on the linked model, which a plan
    administrator without Sales or POS rights lacks; an empty link set changes nothing.
    """
    for record, vals in zip(records, vals_list):
        for name in [name for name in vals if record._fields[name].type == 'many2many' and not record[name]]:
            del vals[name]
    return vals_list

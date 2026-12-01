from datetime import timedelta
from typing import Callable

from odoo import fields

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit
from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base.exceptions import IncentiveRefusal

# State machine of a period: open -> frozen -> locked (lock and reopen come with the statements task).
TRANSITIONS = {'open': ('frozen',), 'frozen': ('locked',), 'locked': ()}

# Detectors of anomalies: callables ``(period) -> list of dicts`` with kind, res_model, res_id, text.
# Later areas append theirs with ``register_detector``; this file stays as it is.
DETECTORS: list[Callable] = []


def register_detector(detector: Callable) -> Callable:
    """Add ``detector`` to the preview; usable as a decorator."""
    if detector not in DETECTORS:
        DETECTORS.append(detector)
    return detector


@register_detector
def detect_missing_attribution(period) -> list[dict]:
    """Paid POS orders of the period that have no employee, session or store.

    Requirements: FR-SAP-0048
    """
    start = fields.Datetime.to_datetime(period.date_from)
    end = fields.Datetime.to_datetime(period.date_to) + timedelta(days=1)
    # The caller may run the preview without any POS right: only ids of the period's own company are
    # read, after the caller's right to change the period was checked.
    orders = period.env['pos.order'].sudo().search([
        ('company_id', '=', period.company_id.id),
        ('state', 'in', ('paid', 'done')),
        ('date_order', '>=', start), ('date_order', '<', end),
        '|', '|', ('employee_id', '=', False), ('session_id', '=', False), ('config_id', '=', False),
    ])
    return [{
        'kind': 'missing_attribution', 'res_model': 'pos.order', 'res_id': order.id,
        'text': period.env._('POS order %s has no employee, session or store.', order.name),
    } for order in orders]


def _lock_row(period) -> None:
    """Serialize concurrent state changes of one period, then re-read its state."""
    period.env.cr.execute('SELECT id FROM incentive_period WHERE id = %s FOR UPDATE', (period.id,))
    period.invalidate_recordset(['state'])


def preview(period):
    """Replace the anomalies of ``period`` with what the detectors find now; return them.

    Requirements: FR-SAP-0048
    """
    period.check_access('write')
    if period.state == 'locked':
        raise IncentiveRefusal(period.env._('A locked period cannot be previewed.'), 'period_locked')
    period.anomaly_ids.unlink()
    values = [dict(found, period_id=period.id) for detector in DETECTORS for found in detector(period)]
    return period.env['incentive.period.anomaly'].create(values)


def freeze(period):
    """Freeze an open period, stamp it and write the audit event.

    Requirements: FR-SAP-0048, FR-SAP-0066
    """
    period.check_access('write')
    _lock_row(period)
    if 'frozen' not in TRANSITIONS[period.state]:
        raise IncentiveRefusal(
            period.env._('Only an open period can be frozen; %s is %s.', period.name, period.state), 'invalid_transition')
    old_state = period.state
    period._apply_state({'state': 'frozen', 'frozen_on': fields.Datetime.now()})
    audit.log(period.env, 'period_state_changed', period, old={'state': old_state}, new={'state': 'frozen'})
    return period

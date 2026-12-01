import logging
from contextlib import contextmanager
from datetime import date, datetime

from odoo import fields

_logger = logging.getLogger(__name__)

PAYMENT_CHANGED = 'payment_changed'


@contextmanager
def guarded():
    """Run a native hook's incentive work so that nothing it raises reaches the native code.

    Requirements: BR-SAP-0010
    """
    try:
        yield
    except Exception:  # noqa: BLE001 - a hook must never break the native action; the daily sweep recovers
        _logger.exception('Incentive source event could not be recorded')


def payment_key_suffix(record) -> str:
    """The key part of a payment state event: the residual of the invoice in cents.

    Requirements: FR-SAP-0039
    """
    return str(int(round(record.amount_residual * 100)))


def record_event(env, event_type: str, record, event_date, paid_amount=None, key_suffix: str = '') -> None:
    """Queue one source event for ``record`` with a single keyed INSERT; a repeated key is ignored.

    The event key is ``<model>:<id>:<event_type>`` and, with ``key_suffix``, ``<model>:<id>:<event_type>:<suffix>``.
    The insert is one statement without savepoint so the user's save pays one statement. It never
    raises into the caller: a failure is logged and the daily sweep recovers the event.

    Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
    """
    try:
        key = '%s:%d:%s' % (record._name, record.id, event_type)
        if key_suffix:
            key = '%s:%s' % (key, key_suffix)
        if isinstance(event_date, datetime):
            event_date = event_date.date()
        company = record.company_id if 'company_id' in record._fields and record.company_id else env.company
        currency = record.currency_id if 'currency_id' in record._fields and record.currency_id else company.currency_id
        env.cr.execute(
            'INSERT INTO incentive_source_event '
            '(company_id, currency_id, event_key, event_type, res_model, res_id, event_date, paid_amount, '
            'state, attempts, create_uid, create_date, write_uid, write_date) '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', 0, %s, now() AT TIME ZONE 'UTC', %s, now() AT TIME ZONE 'UTC') "
            'ON CONFLICT (event_key) DO NOTHING',
            (company.id, currency.id, key, event_type, record._name, record.id,
             event_date if isinstance(event_date, date) else fields.Date.today(),
             paid_amount or 0.0, env.uid, env.uid))
    except Exception:  # noqa: BLE001 - never raise into native code (BR-SAP-0010)
        _logger.exception('Incentive source event %s of %s,%s could not be recorded', event_type, record._name, record.id)

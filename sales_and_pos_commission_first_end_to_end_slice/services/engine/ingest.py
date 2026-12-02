import logging
from contextlib import contextmanager
from datetime import date, datetime

import psycopg2

from odoo import fields

_logger = logging.getLogger(__name__)

PAYMENT_CHANGED = 'payment_changed'


@contextmanager
def guarded():
    """Run a native hook's incentive work so that nothing it raises reaches the native code.

    A database error is not swallowed: the statement that failed has aborted the native transaction, so
    the real error must surface (and Odoo may retry it). Each statement of the hooks runs in its own
    savepoint, so the errors that reach this point are not of the incentive work.

    Requirements: BR-SAP-0010
    """
    try:
        yield
    except psycopg2.Error:
        raise
    except Exception:  # noqa: BLE001 - a hook must never break the native action; the daily sweep recovers
        _logger.exception('Incentive source event could not be recorded')


def payment_key_suffix(record) -> str:
    """The key part of a payment state event: the residual of the invoice in cents.

    Requirements: FR-SAP-0039
    """
    return str(residual_cents(record.amount_residual))


def residual_cents(amount) -> int:
    """An amount in cents, so two residuals compare without float noise.

    Requirements: FR-SAP-0039
    """
    return int(round((amount or 0.0) * 100))


def record_event(env, event_type: str, record, event_date, paid_amount=None, key_suffix: str = '',
                 occurrence: bool = False) -> None:
    """Queue one source event for ``record`` with a single keyed INSERT; a repeated key is ignored.

    The event key is ``<model>:<id>:<event_type>`` and, with ``key_suffix``, ``<model>:<id>:<event_type>:<suffix>``.
    With ``occurrence`` the same statement counts the events already queued under that key and, when
    there are some, appends their number: the first occurrence keeps the plain key, a later one (a
    reconfirmed order, a reposted invoice, an invoice paid again) is a new event. The hooks pass it
    because a native action never fires twice for one occurrence; a direct call leaves it off so a
    repeated call stays idempotent.
    The insert runs alone in a savepoint, so a database error undoes only the event and never aborts
    the native transaction. It never raises into the caller: a failure is logged.

    Requirements: FR-SAP-0039, NFR-SAP-0001, BR-SAP-0010
    """
    try:
        base = '%s:%d:%s' % (record._name, record.id, event_type)
        if key_suffix:
            base = '%s:%s' % (base, key_suffix)
        if isinstance(event_date, datetime):
            event_date = event_date.date()
        company = record.company_id if 'company_id' in record._fields and record.company_id else env.company
        currency = record.currency_id if 'currency_id' in record._fields and record.currency_id else company.currency_id
        key_sql = "%s || CASE WHEN earlier.n = 0 THEN '' ELSE ':' || earlier.n END" if occurrence else '%s'
        statement = (
            'INSERT INTO incentive_source_event '
            '(company_id, currency_id, event_key, event_type, res_model, res_id, event_date, paid_amount, '
            'state, attempts, create_uid, create_date, write_uid, write_date) '
            'SELECT %s, %s, ' + key_sql + ", %s, %s, %s, %s, %s, 'pending', 0, %s, now() AT TIME ZONE 'UTC', %s, "
            "now() AT TIME ZONE 'UTC'")
        params = [company.id, currency.id, base, event_type, record._name, record.id,
                  event_date if isinstance(event_date, date) else fields.Date.today(),
                  paid_amount, env.uid, env.uid]
        if occurrence:
            statement += (
                ' FROM (SELECT count(*) AS n FROM incentive_source_event WHERE res_model = %s AND res_id = %s '
                "AND event_type = %s AND (event_key = %s OR starts_with(event_key, %s || ':'))) AS earlier")
            params += [record._name, record.id, event_type, base, base]
        statement += ' ON CONFLICT (event_key) DO NOTHING'
        with env.cr.savepoint(flush=False):
            env.cr.execute(statement, params)
    except Exception:  # noqa: BLE001 - never raise into native code (BR-SAP-0010)
        _logger.exception('Incentive source event %s of %s,%s could not be recorded', event_type, record._name, record.id)

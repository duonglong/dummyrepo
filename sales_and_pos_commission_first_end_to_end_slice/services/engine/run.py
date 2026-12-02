import logging
from dataclasses import dataclass
from typing import Callable

from odoo import fields

_logger = logging.getLogger(__name__)

BATCH_LIMIT = 1000

# First key of the advisory lock that lets one run per company work at a time; the second key is the company.
ADVISORY_LOCK_NAMESPACE = 0x1AC3

# {event_type: callable(env, event)}; later tasks register their handlers here. An event whose type
# has no handler is never taken and stays pending.
HANDLERS: dict[str, Callable] = {}


@dataclass(frozen=True)
class RunStats:
    run_id: int | None
    done: int
    failed: int
    pending: int
    lag_seconds: int


def _pending_summary(env, company):
    """(number of pending events of the company, seconds the oldest has waited)."""
    env.cr.execute(
        "SELECT count(*), min(create_date) FROM incentive_source_event WHERE company_id = %s AND state = 'pending'",
        (company.id,))
    count, oldest = env.cr.fetchone()
    lag = int((fields.Datetime.now() - oldest).total_seconds()) if oldest else 0
    return count, max(lag, 0)


def process_pending(env, company, limit: int = BATCH_LIMIT) -> RunStats:
    """Process up to ``limit`` (at most 1,000) pending events of ``company`` and record the run.

    A transaction-level advisory lock per company serialises the runs: a second run of the company
    returns at once with no run record, as does a company with no event a handler can take. Events are taken with FOR UPDATE SKIP LOCKED, so two runs never
    take the same event. Each event
    runs in its own savepoint: a handler that raises marks its event failed with the error and the
    others still complete.

    Requirements: FR-SAP-0039, NFR-SAP-0006
    """
    env.cr.execute('SELECT pg_try_advisory_xact_lock(%s, %s)', (ADVISORY_LOCK_NAMESPACE, company.id))
    if not env.cr.fetchone()[0]:
        _logger.info('Incentive engine run of company %s skipped: another run holds the lock', company.id)
        return RunStats(None, 0, 0, 0, 0)
    Event = env['incentive.source.event']
    Event.flush_model()
    env.cr.execute(
        "SELECT 1 FROM incentive_source_event WHERE company_id = %s AND state = 'pending' "
        'AND event_type = ANY(%s) LIMIT 1', (company.id, list(HANDLERS)))
    if not env.cr.fetchone():
        # nothing a handler could take: no run record, so the runs list keeps the passes that did work
        pending, lag = _pending_summary(env, company)
        return RunStats(None, 0, 0, pending, lag)
    # The run and event states are written by this service only: the models grant users no write,
    # so each of these writes is elevated, after the caller reached the engine through the cron or code.
    run = env['incentive.calculation.run'].sudo().create({
        'company_id': company.id, 'started': fields.Datetime.now(), 'state': 'running'})
    env.cr.execute(
        "SELECT id FROM incentive_source_event WHERE company_id = %s AND state = 'pending' "
        'AND event_type = ANY(%s) ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED',
        (company.id, list(HANDLERS), min(limit, BATCH_LIMIT)))
    done = failed = 0
    for event in Event.browse([row[0] for row in env.cr.fetchall()]):
        values = {'run_id': run.id, 'attempts': event.attempts + 1}
        try:
            with env.cr.savepoint():
                HANDLERS[event.event_type](env, event)
            values.update(state='done', error=False)
            done += 1
        except Exception as error:  # noqa: BLE001 - recorded on the event, the batch goes on
            _logger.exception('Incentive event %s failed', event.event_key)
            values.update(state='failed', error='%s: %s' % (type(error).__name__, error))
            failed += 1
        # elevated write: the event model grants no user write (see the run creation above)
        event.sudo().write(values)
    Event.flush_model()  # the count below reads the table
    pending, lag = _pending_summary(env, company)
    run.write({
        'finished': fields.Datetime.now(), 'done_count': done, 'failed_count': failed,
        'pending_count': pending, 'queue_lag_seconds': lag, 'state': 'partial' if failed else 'done'})
    return RunStats(run.id, done, failed, pending, lag)

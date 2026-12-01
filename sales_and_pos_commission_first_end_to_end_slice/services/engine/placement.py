from calendar import monthrange
from datetime import date, timedelta

from psycopg2.errors import UniqueViolation

from odoo.exceptions import ConcurrencyError
from odoo.tools import mute_logger


def _month_period_values(company, start: date) -> dict:
    """Values of the calendar-month period that starts on ``start``."""
    return {
        'name': start.strftime('%Y-%m'), 'company_id': company.id, 'date_from': start,
        'date_to': start.replace(day=monthrange(start.year, start.month)[1]),
    }


def _create_period(env, company, values: dict):
    """Create the period; when another process created it first, return that one locked.

    A lost race leaves the winner's row invisible to this snapshot (REPEATABLE READ). Then
    ConcurrencyError makes Odoo's request retry run the whole placement again on a fresh
    snapshot; a cron caller has no such retry and must retry this error itself.
    """
    try:
        with env.cr.savepoint(), mute_logger('odoo.sql_db'):
            return env['incentive.period'].create(values)
    except UniqueViolation:
        existing = env['incentive.period'].search([
            ('company_id', '=', company.id), ('date_from', '=', values['date_from']),
            ('date_to', '=', values['date_to'])], limit=1)
        if not existing:
            raise ConcurrencyError('The period was created by another transaction; retry.')
        env.cr.execute('SELECT id FROM incentive_period WHERE id = %s FOR UPDATE', (existing.id,))
        return existing


def target_period(env, company, day: date):
    """The period of ``company`` that takes an event dated ``day``.

    Requirements: BR-SAP-0006, FR-SAP-0048

    That is the period containing ``day`` when it is open, else the next open period; the next
    period is created, continuous with the last one, when none is open. Only the company's own
    periods are read.
    """
    periods = env['incentive.period'].search(
        [('company_id', '=', company.id), ('date_to', '>=', day)], order='date_from')
    for period in periods:
        # the state is read under the period's row lock, as freeze changes it under the same lock
        env.cr.execute('SELECT id FROM incentive_period WHERE id = %s FOR UPDATE', (period.id,))
        period.invalidate_recordset(['state'])
        if period.state == 'open':
            return period
    if periods:
        start = periods[-1].date_to + timedelta(days=1)
    else:
        earlier = env['incentive.period'].search(
            [('company_id', '=', company.id), ('date_to', '<', day)], order='date_to desc', limit=1)
        start = max(day.replace(day=1), earlier.date_to + timedelta(days=1)) if earlier else day.replace(day=1)
    return _create_period(env, company, _month_period_values(company, start))

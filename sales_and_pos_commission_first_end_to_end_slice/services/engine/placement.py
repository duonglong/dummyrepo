from calendar import monthrange
from datetime import date, timedelta

from odoo.exceptions import ConcurrencyError

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.base import audit


def _month_period_values(company, start: date) -> dict:
    """Values of the calendar-month period that starts on ``start``."""
    return {
        'name': start.strftime('%Y-%m'), 'company_id': company.id, 'date_from': start,
        'date_to': start.replace(day=monthrange(start.year, start.month)[1]),
    }


def _source_label(source) -> str:
    """The reference of the record that caused a creation, or 'unknown'."""
    return f'{source._name} {source.id}' if source else 'unknown'


def _lock_period(env, company, values: dict):
    """The company's period of these dates with its row locked, or an empty recordset."""
    period = env['incentive.period'].search([
        ('company_id', '=', company.id), ('date_from', '=', values['date_from']),
        ('date_to', '=', values['date_to'])], limit=1)
    if period:
        env.cr.execute('SELECT id FROM incentive_period WHERE id = %s FOR UPDATE', (period.id,))
    period.invalidate_recordset(['state'])
    return period


def _create_period(env, company, values: dict, source=None):
    """Create the period once, however many placements race for it; audit it when this call created it.

    Requirements: BR-SAP-0006, FR-SAP-070

    The insert is raw SQL (the unique constraint is the arbiter): the period is a plain open month, so no
    model guard applies, and only this one insert runs without the caller's rights. A lost race leaves the
    winner's row invisible to this snapshot (REPEATABLE READ): ConcurrencyError then makes Odoo's request
    retry run the whole placement again on a fresh snapshot; a cron caller has no such retry and must retry
    this error itself.
    """
    env.flush_all()
    label = _source_label(source)
    env.cr.execute(
        """INSERT INTO incentive_period (name, company_id, date_from, date_to, state, created_by_source,
                                         create_uid, write_uid, create_date, write_date)
           VALUES (%s, %s, %s, %s, 'open', %s, %s, %s, now() at time zone 'utc', now() at time zone 'utc')
           ON CONFLICT (company_id, date_from, date_to) DO NOTHING RETURNING id""",
        (values['name'], company.id, values['date_from'], values['date_to'], label, env.uid, env.uid))
    created = env.cr.fetchone()
    env.invalidate_all()
    period = _lock_period(env, company, values)
    if not period:
        raise ConcurrencyError('The period was created by another transaction; retry.')
    if created:
        audit.log(env, 'period_created', period, new={'source': label}, note=f'Created by {label}')
    return period


def target_period(env, company, day: date, source=None):
    """The period of ``company`` that takes an event dated ``day``.

    Requirements: BR-SAP-0006, FR-SAP-0048, FR-SAP-070

    Walks the calendar months from the month of ``day``: the first month whose period is open takes the
    event. A month with no period is created open and audited with ``source`` (a sale, or 'unknown'), so
    an event never skips a month that has no period. Only the company's own periods are read or created.
    """
    start = day.replace(day=1)
    while True:
        values = _month_period_values(company, start)
        # the state is read under the period's row lock, as freeze changes it under the same lock
        period = _lock_period(env, company, values)
        if not period:
            return _create_period(env, company, values, source)
        if period.state == 'open':
            return period
        start = period.date_to + timedelta(days=1)

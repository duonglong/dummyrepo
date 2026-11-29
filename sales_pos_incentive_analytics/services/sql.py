"""Shared SQL fragments of the analytics views.

A view's query starts with ``with_rates()``, joins ``rate_joins(...)`` on every source
branch and converts each amount with ``to_company(...)``; the state of an amount is
split into columns by ``bucket_case(...)``.
"""
from odoo.tools import SQL

EARNING_BUCKETS = ('pending', 'earned', 'held', 'approved', 'exported', 'reconciled')
COST_BUCKETS = ('earned', 'held', 'approved', 'exported', 'reconciled')
LIABILITY_BUCKETS = ('earned', 'held', 'approved')
ALL_BUCKETS = ('estimated',) + EARNING_BUCKETS


def rate_cte() -> SQL:
    """Return the SELECT of the rate ranges (currency_id, company_id, date_from, date_to, rate).

    A range holds from ``date_from`` (included) to ``date_to`` (excluded). The first
    range of a currency reaches back to the beginning of time and the last one to its
    end. A company's own rates come first; the shared ones (rate without company)
    fill in for a currency the company has no rate of its own.

    Requirements: FR-SAP3-0018
    """
    return SQL("""
        SELECT g.currency_id, co.id AS company_id, g.date_from, g.date_to, g.rate
          FROM (
                SELECT r.currency_id, r.company_id, r.rate,
                       CASE WHEN LAG(r.name) OVER w IS NULL THEN '-infinity'::date ELSE r.name END AS date_from,
                       COALESCE(LEAD(r.name) OVER w, 'infinity'::date) AS date_to
                  FROM res_currency_rate r
                WINDOW w AS (PARTITION BY r.currency_id, r.company_id ORDER BY r.name)
          ) g
          JOIN res_company co ON g.company_id = co.id OR (
                g.company_id IS NULL AND NOT EXISTS (
                    SELECT 1 FROM res_currency_rate x
                     WHERE x.currency_id = g.currency_id AND x.company_id = co.id))
    """)


def with_rates() -> SQL:
    """Return the ``WITH rate_ranges AS (...)`` prefix of a view's query.

    Requirements: FR-SAP3-0018
    """
    return SQL("WITH rate_ranges AS (%s)", rate_cte())


def rate_joins(currency_sql: SQL, company_sql: SQL, date_sql: SQL) -> SQL:
    """Return the JOINs that expose the aliases ``rs``, ``rc`` and ``cc`` for ``to_company``.

    ``rs`` is the rate of the source currency and ``rc`` the rate of the company
    currency, both valid on the date; ``cc`` is the company currency.

    Requirements: FR-SAP3-0018
    """
    return SQL("""
        LEFT JOIN res_company rco ON rco.id = %(company)s
        LEFT JOIN res_currency cc ON cc.id = rco.currency_id
        LEFT JOIN rate_ranges rs ON rs.currency_id = %(currency)s AND rs.company_id = %(company)s
             AND %(date)s >= rs.date_from AND %(date)s < rs.date_to
        LEFT JOIN rate_ranges rc ON rc.currency_id = rco.currency_id AND rc.company_id = %(company)s
             AND %(date)s >= rc.date_from AND %(date)s < rc.date_to
    """, currency=currency_sql, company=company_sql, date=date_sql)


def to_company(amount_sql: SQL, currency_sql: SQL, company_sql: SQL, date_sql: SQL) -> SQL:
    """Return the amount in the company currency at Odoo's stored rate on the date.

    Odoo stores a rate as units of the currency per unit of the company currency, so
    ``amount * company_rate / source_rate``; a missing rate counts as 1. Needs the
    joins of ``rate_joins`` with the same currency, company and date.

    Requirements: FR-SAP3-0018
    """
    return SQL(
        "ROUND(CAST(%(amount)s * COALESCE(rc.rate, 1) / COALESCE(rs.rate, 1) AS numeric), COALESCE(cc.decimal_places, 2))",
        amount=amount_sql, currency=currency_sql, company=company_sql, date=date_sql,
    )


def bucket_case(
    state_sql: SQL,
    kind: str,
    amount_sql: SQL = SQL("amount"),
    batch_sql: SQL = SQL("batch_id"),
    batch_state_sql: SQL = SQL("NULL"),
) -> dict[str, SQL]:
    """Return one amount column per state bucket, plus ``amount_cost`` and ``amount_liability``.

    ``kind`` is ``earning`` (the state is the bucket, a reversed earning is left out),
    ``adjustment`` (an approved adjustment is approved, or exported / reconciled once
    in a batch, by the state of the batch) or ``estimate`` (always estimated). A column
    holds 0 for the rows of another bucket, so a sum never mixes two buckets
    (BR-SAP3-0002). Liability is earned, held and approved amounts not yet in a batch.

    Requirements: BR-SAP3-0002
    """
    if kind not in ('earning', 'adjustment', 'estimate'):
        raise ValueError("Unknown bucket kind %r" % kind)
    conditions = {name: SQL("FALSE") for name in ALL_BUCKETS}
    if kind == 'estimate':
        conditions['estimated'] = SQL("TRUE")
    elif kind == 'earning':
        for name in EARNING_BUCKETS:
            conditions[name] = SQL("%s = %s", state_sql, name)
    else:
        conditions['approved'] = SQL("%s = 'approved' AND %s IS NULL", state_sql, batch_sql)
        conditions['exported'] = SQL(
            "%s = 'approved' AND %s IS NOT NULL AND %s IS DISTINCT FROM 'reconciled'", state_sql, batch_sql, batch_state_sql)
        conditions['reconciled'] = SQL(
            "%s = 'approved' AND %s IS NOT NULL AND %s = 'reconciled'", state_sql, batch_sql, batch_state_sql)
    columns = {
        'amount_' + name: SQL("CASE WHEN %s THEN %s ELSE 0 END", condition, amount_sql)
        for name, condition in conditions.items()
    }
    columns['amount_cost'] = SQL(" + ").join(columns['amount_' + name] for name in COST_BUCKETS)
    columns['amount_liability'] = SQL(" + ").join(
        SQL("CASE WHEN %s AND %s IS NULL THEN %s ELSE 0 END", conditions[name], batch_sql, amount_sql)
        for name in LIABILITY_BUCKETS)
    return columns

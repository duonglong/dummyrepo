from datetime import date

from odoo.addons.sales_and_pos_commission_first_end_to_end_slice.services.plan.lifecycle import FROZEN_STATES

DEFAULT_SETTLEMENT_FREQUENCY = 'monthly'
MONTHS_PER_QUARTER = 3


def _fiscal_quarter_start(plan, day: date) -> date:
    """First day of the fiscal quarter of ``plan``'s company that contains ``day``."""
    year_start_month = int(plan.company_id.fiscalyear_last_month) % 12 + 1
    months_into_year = (day.month - year_start_month) % 12
    start_month = day.month - months_into_year % MONTHS_PER_QUARTER
    if start_month < 1:
        return date(day.year - 1, start_month + 12, 1)
    return date(day.year, start_month, 1)


def _frequency_as_of(plan, day: date) -> str | None:
    approved = plan.version_ids.filtered(lambda v: v.state in FROZEN_STATES and v.date_start <= day)
    latest = approved.sorted(lambda v: (v.date_start, v.number))[-1:]
    return latest.settlement_frequency or None


def settlement_frequency_for(plan: "incentive.plan", period: date) -> str:
    """Settlement frequency of the latest approved version of ``plan`` that starts by the first day of the settlement period.

    Requirements: FR-SAP-068

    ``period`` is any date inside the period. A quarterly settlement period is a fiscal
    quarter of the plan's company. A plan with no approved version settles monthly.
    """
    frequency = _frequency_as_of(plan, period.replace(day=1))
    if frequency == 'quarterly':
        frequency = _frequency_as_of(plan, _fiscal_quarter_start(plan, period))
    return frequency or DEFAULT_SETTLEMENT_FREQUENCY

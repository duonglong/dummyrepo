"""Earnings of a sale: credits, the amount of each rule on each line, and the ledger rows that hold them.

Requirements: FR-SAP-0012, FR-SAP-0031, FR-SAP-0040, FR-SAP-0041, BR-SAP-0002, NFR-SAP-0003
"""
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from psycopg2.errors import UniqueViolation

from odoo import fields
from odoo.tools import mute_logger

from ..attribution import capture as attribution_capture
from ..base.exceptions import IncentiveRefusal
from ..calc import amounts, money
from ..calc.types import ZERO, LineCtx, RuleTerms
from . import context, placement

# the events that reach each milestone of a plan version
MILESTONE_EVENTS = {
    'pos_paid': ('pos_paid',), 'so_confirmed': ('so_confirmed',), 'inv_posted': ('inv_posted',),
    'inv_paid': ('payment_changed',), 'collected': ('payment_changed',),
}
CHANNELS = {'pos.order': ('pos', 'both'), 'sale.order': ('sale', 'both'), 'account.move': ('sale', 'both')}
RATE_PRECISION = Decimal('0.000001')


@dataclass(frozen=True)
class Participant:
    """What one employee is credited on one line: every role row of the employee summed into one share.

    Requirements: BR-SAP-0002, FR-SAP-0040
    """
    employee_id: object
    role_id: object
    pos_config_id: object
    share_percent: float


@dataclass(frozen=True)
class EarningContext:
    """What every line of one event shares: the period, the currency rate, the released share and the sale date.

    Requirements: FR-SAP-0040
    """
    period: object
    rate: Decimal
    release: Decimal
    sale_date: date


@dataclass(frozen=True)
class SourceLine:
    """One line of a source document as the earning sees it, in the document's currency.

    Requirements: FR-SAP-0040
    """
    model: str
    id: int
    order: object
    order_line_id: int
    net: Decimal
    cost: Decimal
    quantity: Decimal
    category: str


def versions_for(env, event, record):
    """The active plan versions of the event's company that count this event at their milestone.

    Requirements: FR-SAP-0031

    Template plans are not paying plans; the version must cover the event date and the plan's channel
    must include the document's channel.
    """
    milestones = [name for name, events in MILESTONE_EVENTS.items() if event.event_type in events]
    return env['incentive.plan.version'].search([
        ('state', '=', 'active'), ('company_id', '=', event.company_id.id), ('milestone', 'in', milestones),
        ('plan_id.active', '=', True), ('plan_id.is_template', '=', False),
        ('plan_id.channel', 'in', CHANNELS.get(record._name, ())),
        ('date_start', '<=', event.event_date), '|', ('date_end', '=', False), ('date_end', '>=', event.event_date),
    ])


def document_date(record):
    """The date of the sale: the order date or the invoice date.

    Requirements: FR-SAP-0040
    """
    if record._name == 'account.move':
        return record.invoice_date or record.date
    return fields.Datetime.to_datetime(record.date_order).date()


def source_lines(record, version) -> list:
    """The lines of the document that can earn, with their net amount (gross when the plan says so) and cost.

    Requirements: FR-SAP-0031
    """
    gross = version.gross_or_net == 'gross'
    if record._name == 'pos.order':
        return [SourceLine('pos.order.line', line.id, record, line.id,
                           money.to_decimal(line.price_subtotal_incl if gross else line.price_subtotal),
                           money.to_decimal(line.total_cost), money.to_decimal(line.qty),
                           line.product_id.categ_id.name or '') for line in record.lines]
    if record._name == 'sale.order':
        return [SourceLine('sale.order.line', line.id, record, line.id,
                           money.to_decimal(line.price_total if gross else line.price_subtotal),
                           money.to_decimal(line.purchase_price * line.product_uom_qty),
                           money.to_decimal(line.product_uom_qty), line.product_id.categ_id.name or '')
                for line in record.order_line.filtered(lambda line: not line.display_type)]
    lines = []
    for line in record.invoice_line_ids.filtered(lambda line: line.display_type == 'product' and line.sale_line_ids):
        sale_line = line.sale_line_ids[:1]
        lines.append(SourceLine(
            'account.move.line', line.id, sale_line.order_id, sale_line.id,
            money.to_decimal(line.price_total if gross else line.price_subtotal),
            money.to_decimal(sale_line.purchase_price * line.quantity), money.to_decimal(line.quantity),
            line.product_id.categ_id.name or ''))
    return lines


def conversion_rate(env, source, target, company, day) -> Decimal:
    """Odoo's rate from the source to the plan currency on the sale date; refuse when a currency has no rate.

    Requirements: FR-SAP-0040, BR-SAP-0005
    """
    if source == target:
        return Decimal('1')
    for currency in (source, target):
        # existence check of the stored rates only: the engine user may lack accounting rights
        if currency != company.currency_id and not env['res.currency.rate'].sudo().search_count([
                ('currency_id', '=', currency.id), ('company_id', 'in', (False, company.root_id.id))]):
            raise IncentiveRefusal(
                env._('No exchange rate is set for %(currency)s.', currency=currency.name), 'no_rate')
    # the ledger stores 6 decimals: that stored rate is the one applied, so the row reproduces its own base
    return money.to_decimal(env['res.currency']._get_conversion_rate(source, target, company, day)).quantize(
        RATE_PRECISION, rounding=ROUND_HALF_UP)


def attainment_percent(env, employee, version, day) -> Decimal:
    """Attainment of the period: the actuals of the employee's assignments over their prorated targets.

    Requirements: FR-SAP-0012

    A stub until the attainment snapshot exists (EMPTY-39): it reads the assigned targets' actuals.
    """
    assignments = env['incentive.target.assignment'].search([
        ('employee_id', '=', employee.id), ('state', '=', 'active'), ('company_id', '=', version.company_id.id),
        ('target_id.plan_id', '=', version.plan_id.id), ('date_from', '<=', day), ('date_to', '>=', day)])
    target = sum(assignments.mapped('prorated_value'))
    if not target:
        return ZERO
    return money.CONTEXT.divide(
        money.CONTEXT.multiply(money.to_decimal(sum(assignments.mapped('actual_amount'))), Decimal('100')),
        money.to_decimal(target))


def rule_terms(rule) -> RuleTerms:
    """The terms of a rule for the calculation core.

    Requirements: FR-SAP-0012
    """
    return RuleTerms(
        rule_type=rule.rule_type, rate_percent=money.to_decimal(rule.rate_percent),
        tiers=tuple((money.to_decimal(tier.from_percent), money.to_decimal(tier.to_percent) if tier.to_percent else None,
                     money.to_decimal(tier.rate_percent)) for tier in rule.tier_ids.sorted('from_percent')))


def _stored(value: Decimal) -> float:
    """A Decimal as the float an Odoo field stores; the value was already rounded to the currency."""
    return float(value)


def _payable_rules(version, day):
    """The rules this build pays, in evaluation order: flat and tiered percent rules without conditions."""
    return version.rule_ids.filtered(
        lambda rule: rule.rule_type in ('flat', 'tiered') and rule.amount_mode == 'percent' and not rule.condition_ids
        and (not rule.date_from or rule.date_from <= day) and (not rule.date_to or rule.date_to >= day)
    ).sorted(lambda rule: (rule.priority, rule.id))


def create_once(env, model, key_field, values):
    """Create the row unless one with the same key exists, also when another job creates it at once.

    Requirements: FR-SAP-0041, NFR-SAP-0003

    Returns the new row, or an empty recordset when the key was taken.
    """
    if model.search_count([(key_field, '=', values[key_field])]):
        return model.browse()
    try:
        with env.cr.savepoint(), mute_logger('odoo.sql_db'):
            return model.create(values)
    except UniqueViolation:
        return model.browse()


def _participants(env, order, version) -> dict:
    """The captured credit of an order under the version, {order line id (0 = whole order): rows}."""
    rows = attribution_capture.capture(env, order, version)
    if version.role_ids:
        rows = rows.filtered(lambda row: row.role_id in version.role_ids)
    grouped = {}
    for row in rows:
        grouped[row.line_id] = grouped.get(row.line_id, env['incentive.attribution']) | row
    return grouped


def _per_employee(rows) -> list:
    """One participant per employee: shares of several roles on one line add up, the first role is kept."""
    totals = {}
    for row in rows:
        known = totals.get(row.employee_id.id)
        share = row.share_percent + (known.share_percent if known else 0.0)
        totals[row.employee_id.id] = Participant(
            row.employee_id, known.role_id if known else row.role_id,
            known.pos_config_id if known else row.pos_config_id, share)
    return list(totals.values())


def earn_event(env, event, record, version):
    """Credit every participant of every line of the document and earn each payable rule once.

    Requirements: FR-SAP-0012, FR-SAP-0031, FR-SAP-0040, FR-SAP-0041, BR-SAP-0002

    Reprocessing creates nothing new: every credit and earning has a unique key.
    """
    lines = source_lines(record, version)
    if not lines:
        return
    sale_date = document_date(record)
    period = placement.target_period(env, event.company_id, event.event_date)
    release = _release_share(record, version)
    if release is None:
        return
    source_currency = record.currency_id
    rate = conversion_rate(env, source_currency, version.currency_id, event.company_id, sale_date)
    shared = EarningContext(period, rate, release, sale_date)
    participants = {}
    attainments = {}
    for line in lines:
        if line.order.id not in participants:
            participants[line.order.id] = _participants(env, line.order, version)
        by_line = participants[line.order.id]
        rows = by_line.get(line.order_line_id) or by_line.get(0, env['incentive.attribution'])
        for person in _per_employee(rows):
            if person.employee_id.id not in attainments:
                attainments[person.employee_id.id] = attainment_percent(env, person.employee_id, version, sale_date)
            _earn_line(env, event, record, version, line, person, shared, attainments[person.employee_id.id])


def _pays_on_payment(version) -> bool:
    """Whether the plan counts a sale only as the invoice is paid: by its milestone or by its basis."""
    return version.milestone in ('inv_paid', 'collected') or version.basis in ('paid', 'collected')


def _release_share(record, version):
    """The share of the commission the payment releases, or None when nothing is earned yet.

    Requirements: FR-SAP-0031

    Payment and collection are read from the invoice's own payment data only. Without staged release the
    whole commission waits for full payment; with it each payment releases its share.
    """
    if version.basis == 'invoiced' and record._name != 'account.move':
        return None
    if not _pays_on_payment(version):
        return Decimal('1')
    if record._name != 'account.move' or record.move_type != 'out_invoice':
        return None
    currency = record.currency_id
    total = money.to_decimal(currency.round(record.amount_total))
    paid = money.to_decimal(currency.round(record.amount_total - record.amount_residual))
    if not total or paid <= ZERO:
        return None
    share = min(money.CONTEXT.divide(paid, total), Decimal('1'))
    if share < 1 and not version.staged_release:
        return None
    return share


def _earn_line(env, event, record, version, line, row, shared: EarningContext, attainment: Decimal):
    """Store the credit of one participant on one line and the earnings of the payable rules on it."""
    rate, release = shared.rate, shared.release
    rounding = money.to_decimal(version.currency_id.rounding)
    share = money.to_decimal(row.share_percent)
    whole = line.net - line.cost if version.basis == 'margin' else line.net
    source_base = money.round_half_up(
        money.CONTEXT.divide(money.CONTEXT.multiply(whole, share), Decimal('100')),
        money.to_decimal(record.currency_id.rounding))
    credit_key = '%s:%d:%s:%d:%d' % (line.model, line.id, event.event_type, version.id, row.employee_id.id)
    credit = create_once(env, context.engine_ledger(env['incentive.credit']), 'credit_key', {
        'credit_key': credit_key, 'company_id': event.company_id.id, 'period_id': shared.period.id,
        'version_id': version.id, 'source_model': record._name, 'source_id': record.id,
        'source_line_model': line.model, 'source_line_id': line.id, 'event_type': event.event_type,
        'pos_order_id': line.order.id if line.order._name == 'pos.order' else False,
        'sale_order_id': line.order.id if line.order._name == 'sale.order' else False,
        'employee_id': row.employee_id.id, 'pos_config_id': row.pos_config_id.id, 'role_id': row.role_id.id,
        'share_percent': row.share_percent, 'source_currency_id': record.currency_id.id,
        'source_base': _stored(source_base)}) or env['incentive.credit'].search([('credit_key', '=', credit_key)])
    base = money.round_half_up(money.convert(source_base, rate), rounding)
    cost = money.convert(money.to_decimal(line.cost) * share / Decimal('100'), rate)
    ctx = LineCtx(channel='pos' if line.model == 'pos.order.line' else 'sale', category=line.category,
                  net_sales=base, cost=cost, quantity=line.quantity * share / Decimal('100'))
    paid_groups = set()
    for rule in _payable_rules(version, event.event_date):
        if rule.stacking_group and rule.stacking_group in paid_groups:
            continue
        result = amounts.rule_amount(rule_terms(rule), ctx, attainment)
        total = money.round_half_up(result.amount, rounding)
        if total <= ZERO:
            continue
        if rule.stacking_group:
            paid_groups.add(rule.stacking_group)
        values = {
            'company_id': event.company_id.id, 'period_id': shared.period.id, 'employee_id': row.employee_id.id,
            'role_id': row.role_id.id, 'share_percent': row.share_percent, 'pos_config_id': row.pos_config_id.id,
            'version_id': version.id, 'rule_id': rule.id, 'credit_id': credit.id, 'source_model': record._name,
            'source_id': record.id, 'source_line_model': line.model, 'source_line_id': line.id,
            'pos_order_id': credit.pos_order_id.id, 'sale_order_id': credit.sale_order_id.id,
            'event_type': event.event_type, 'currency_id': version.currency_id.id,
            'source_currency_id': record.currency_id.id, 'conversion_rate': _stored(rate),
            'rate_date': shared.sale_date, 'eligible_base': _stored(base), 'rate': _stored(result.rate),
            'formula': '%s: %s x %s%% = %s' % (result.formula, base, result.rate.normalize(), result.amount.normalize()),
            'calculated_amount': _stored(total), 'capped_amount': 0.0}
        key = '%s:%d:%s:%d:%d:%d' % (line.model, line.id, event.event_type, version.id, rule.id, row.employee_id.id)
        if _pays_on_payment(version) and version.staged_release:
            _release_in_steps(env, record, key, values, total, release, rounding)
        else:
            create_once(env, context.engine_ledger(env['incentive.earning']), 'earning_key',
                        dict(values, earning_key=key, amount=_stored(total), state='earned'))


def _release_in_steps(env, record, key, values, total, release, rounding):
    """Earn the paid share of ``total`` and keep the unpaid rest pending; each payment replaces the pending rest.

    Requirements: FR-SAP-0031, FR-SAP-0041

    The released parts and the pending rest of one line, rule and participant share a key prefix. The
    released total is the paid share of the whole commission, so replaying a payment adds nothing.
    """
    Earning = context.engine_ledger(env['incentive.earning'])
    group = Earning.search([
        ('source_line_model', '=', values['source_line_model']), ('source_line_id', '=', values['source_line_id']),
        ('event_type', '=', values['event_type']), ('version_id', '=', values['version_id']),
        ('rule_id', '=', values['rule_id']), ('employee_id', '=', values['employee_id'])])
    released = group.filtered(lambda earning: ':paid:' in earning.earning_key)
    target = money.round_half_up(money.CONTEXT.multiply(total, release), rounding)
    step = target - money.to_decimal(sum(released.mapped('amount')))
    cents = int((money.to_decimal(record.amount_total - record.amount_residual) * Decimal('100')).to_integral_value())
    if step > ZERO:
        create_once(env, Earning, 'earning_key', dict(
            values, earning_key='%s:paid:%d' % (key, cents), amount=_stored(step), calculated_amount=_stored(step),
            state='earned'))
    rest = total - target
    open_rows = group.filtered(lambda earning: ':open:' in earning.earning_key and earning.state == 'pending')
    if open_rows and money.to_decimal(sum(open_rows.mapped('amount'))) == rest:
        return
    open_rows.write({'state': 'reversed'})
    if rest > ZERO:
        create_once(env, Earning, 'earning_key', dict(
            values, earning_key='%s:open:%d' % (key, cents), amount=_stored(rest), calculated_amount=_stored(rest),
            state='pending'))

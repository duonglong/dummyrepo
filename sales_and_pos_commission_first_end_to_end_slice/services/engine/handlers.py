"""The engine's handlers for sale, POS and invoice events, registered when this module is imported.

Requirements: FR-SAP-0031, FR-SAP-0039, FR-SAP-0041
"""
import logging

from . import run, sales

_logger = logging.getLogger(__name__)

EVENT_TYPES = ('pos_paid', 'so_confirmed', 'inv_posted', 'payment_changed')


def handle_sale_event(env, event) -> None:
    """Turn one source event into credits and earnings under every plan version that counts it.

    Requirements: FR-SAP-0012, FR-SAP-0031, FR-SAP-0039, FR-SAP-0041

    A document that no longer exists earns nothing. A failure (for example a missing exchange rate)
    propagates, so the run marks the event failed with the error and the others still complete.
    """
    record = env[event.res_model].browse(event.res_id).exists()
    if not record:
        _logger.info('Incentive event %s: the document is gone', event.event_key)
        return
    for version in sales.versions_for(env, event, record):
        sales.earn_event(env, event, record, version)


run.HANDLERS.update({event_type: handle_sale_event for event_type in EVENT_TYPES})

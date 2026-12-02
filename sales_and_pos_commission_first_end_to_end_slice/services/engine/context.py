"""The context value that lets the engine move the ledger.

Requirements: BR-SAP-0001, FR-SAP-0042
"""

LEDGER_CONTEXT_KEY = 'incentive_ledger_engine'
# An object only this process holds, compared with ``is``: a client can send a key, never this object.
LEDGER_ENGINE = object()


def engine_ledger(records):
    """Return ``records`` with the engine's context, elevated: the ledger grants no user a write or create.

    Requirements: BR-SAP-0001, FR-SAP-0042

    The elevation is for the engine's own ledger writes, made after the caller reached the engine through
    the cron or code; a user never gets this recordset.
    """
    # elevated on purpose: the ledger grants no user a write or create, only the engine moves it
    return records.sudo().with_context(**{LEDGER_CONTEXT_KEY: LEDGER_ENGINE})


def is_engine(env) -> bool:
    """Tell whether the environment carries the engine's ledger context.

    Requirements: BR-SAP-0001
    """
    return env.context.get(LEDGER_CONTEXT_KEY) is LEDGER_ENGINE

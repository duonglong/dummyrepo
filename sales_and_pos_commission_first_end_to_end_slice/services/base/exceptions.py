from odoo.exceptions import UserError


class IncentiveRefusal(UserError):
    """A refusal the person can read, with a stable machine code (e.g. 'self_approval').

    Requirements: FR-SAP-0065, FR-SAP-0066
    """

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class CalcError(ValueError):
    """The calculation could not produce a result from its inputs."""


class SplitError(ValueError):
    """A credit split breaks the plan's cap or allowed roles."""

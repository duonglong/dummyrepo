AUDIT_SERVICE_CONTEXT_KEY = 'incentive_audit_service'


def log(env: "api.Environment", action: str, record: "models.BaseModel", old=None, new=None, note: str = '') -> "models.BaseModel":
    """Write one protected audit event for ``record`` and return it.

    Requirements: FR-SAP-0066

    The event is attributed to the calling user, stamped now, and belongs to the
    record's company (the caller's company when the record has none).
    """
    company = record.company_id if 'company_id' in record._fields and record.company_id else env.company
    # The audit model grants nobody create: the insert alone runs elevated, after the
    # caller's own action passed its checks; the author stays the calling user.
    event = env['incentive.audit.event'].sudo().with_context(**{AUDIT_SERVICE_CONTEXT_KEY: True}).create({
        'company_id': company.id,
        'user_id': env.user.id,
        'action': action,
        'res_model': record._name,
        'res_id': record.id,
        'old_values': old,
        'new_values': new,
        'note': note,
    })
    # hand back the record in the caller's own environment, not the elevated one
    return event.with_env(env)

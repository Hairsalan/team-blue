"""Single entry point for writing audit events."""

import logging

from django.db import DatabaseError

from .models import AuditEvent

logger = logging.getLogger("blueportal.audit")

Category = AuditEvent.Category
Outcome = AuditEvent.Outcome


def _client_ip(request):
    # Direct connections only until Caddy (Phase 4) adds a trusted proxy header.
    return request.META.get("REMOTE_ADDR") or None


def record(*, category, action, outcome=Outcome.SUCCESS, request=None, actor=None, actor_username="",
           target_emp_no=None, target="", detail=None, required=False):
    """Write one audit event.

    required=True is used for sensitive-data access: if the event cannot be
    stored, the exception propagates and the data is NOT shown (fail closed).
    Otherwise failures are logged and the request continues.
    """
    if actor is None and request is not None and getattr(request, "user", None) is not None:
        if request.user.is_authenticated:
            actor = request.user
    event = AuditEvent(
        category=category,
        action=action,
        outcome=outcome,
        actor=actor,
        actor_username=(actor.get_username() if actor is not None else actor_username)[:150],
        target_emp_no=target_emp_no,
        target=str(target)[:150],
        ip_address=_client_ip(request) if request is not None else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:255],
        detail=detail or {},
    )
    try:
        event.save()
    except DatabaseError:
        logger.exception("Could not write audit event %s.%s", category, action)
        if required:
            raise
        return None
    logger.info("audit %s.%s %s actor=%s target=%s", category, action, outcome, event.actor_username,
                target_emp_no or target)
    return event

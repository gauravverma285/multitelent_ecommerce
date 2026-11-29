from __future__ import annotations

from typing import Any

from django.db import models
from django.http import HttpRequest

from apps.audit.models import AuditLog
from core.middleware.request_id import get_request_id
from core.net import client_ip


def record(
    action: str,
    *,
    actor: Any = None,
    target: models.Model | None = None,
    target_type: str = "",
    target_id: str = "",
    changes: dict[str, Any] | None = None,
    request: HttpRequest | None = None,
) -> AuditLog:
    """Write an audit entry in the current context (tenant row or platform row)."""
    is_user = actor is not None and getattr(actor, "is_authenticated", False)
    if target is not None:
        target_type = target_type or target._meta.label_lower
        target_id = target_id or str(target.pk)
    if is_user:
        actor_type = AuditLog.ActorType.USER
    elif request is not None:
        actor_type = AuditLog.ActorType.ANONYMOUS
    else:
        actor_type = AuditLog.ActorType.SYSTEM
    entry = AuditLog(
        actor_user_id=actor.pk if is_user else None,
        actor_type=actor_type,
        action=action,
        target_type=target_type,
        target_id=target_id,
        changes=changes or {},
        ip_address=client_ip(request) if request is not None else None,
        user_agent=(request.headers.get("User-Agent", "")[:512] if request is not None else ""),
        request_id=get_request_id(),
    )
    entry.save()
    return entry

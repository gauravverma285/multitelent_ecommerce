"""Outgoing webhooks (Phase 13, module ``webhooks``)."""

from apps.rbac.registry import tenant_permission

tenant_permission(
    "webhooks",
    "endpoint",
    "manage_settings",
    "Send store events to your own systems (webhook endpoints, delivery log, resend)",
)

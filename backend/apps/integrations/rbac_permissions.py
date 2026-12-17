"""Third-party integrations (Phase 13): provider accounts and their keys."""

from apps.rbac.registry import tenant_permission

tenant_permission(
    "integrations",
    "account",
    "manage_settings",
    "Connect third-party services (couriers, WhatsApp, payouts) and manage their keys",
)

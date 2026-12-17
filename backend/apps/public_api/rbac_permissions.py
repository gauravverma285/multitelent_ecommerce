"""Public API (Phase 13, module ``public_api``)."""

from apps.rbac.registry import tenant_permission

tenant_permission(
    "public_api", "key", "manage_settings", "Create and revoke API keys for the store's public API"
)

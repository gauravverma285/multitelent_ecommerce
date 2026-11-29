from apps.rbac.registry import platform_permission

platform_permission("platform", "tenant", "view", "View tenants, domains and usage")
platform_permission("platform", "tenant", "create", "Create tenants")
platform_permission("platform", "tenant", "edit", "Edit tenants and manage their domains")
platform_permission(
    "platform", "tenant", "manage_settings", "Activate, suspend or deactivate tenants"
)

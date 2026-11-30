from apps.rbac.registry import platform_permission, tenant_permission

# Platform (super admin) permissions
for action in ("view", "create", "edit", "delete"):
    platform_permission("platform", "role", action, f"{action.title()} platform roles")
    platform_permission("platform", "staff", action, f"{action.title()} platform staff")
platform_permission("platform", "audit", "view", "View the platform audit log")
platform_permission("platform", "analytics", "view", "View platform analytics and usage")
platform_permission("platform", "setting", "manage_settings", "Change platform settings")

# Tenant permissions
for action in ("view", "create", "edit", "delete"):
    tenant_permission("rbac", "role", action, f"{action.title()} roles")
    tenant_permission("staff", "user", action, f"{action.title()} staff members")
tenant_permission("staff", "team", "view", "View teams")
tenant_permission("staff", "team", "edit", "Create and edit teams")
tenant_permission("audit", "log", "view", "View this store's audit log")

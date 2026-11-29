from apps.rbac.registry import platform_permission, tenant_permission

# Platform (super admin) permissions
for action in ("view", "create", "edit", "delete"):
    platform_permission("platform", "role", action, f"{action.title()} platform roles")
platform_permission("platform", "staff", "view", "View platform staff")
platform_permission("platform", "staff", "create", "Create platform staff")

# Tenant permissions
for action in ("view", "create", "edit", "delete"):
    tenant_permission("rbac", "role", action, f"{action.title()} roles")
    tenant_permission("staff", "user", action, f"{action.title()} staff members")

from apps.rbac.registry import platform_permission, tenant_permission

platform_permission("platform", "module", "view", "View the module catalog")
tenant_permission("tenant", "module", "view", "View available modules")
tenant_permission("tenant", "module", "manage_settings", "Enable or disable modules")

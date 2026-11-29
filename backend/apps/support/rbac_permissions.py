from apps.rbac.registry import platform_permission, tenant_permission

platform_permission("platform", "support", "view", "View all support tickets")
platform_permission("platform", "support", "edit", "Reply to and manage support tickets")
tenant_permission("support", "ticket", "view", "View this store's support tickets")
tenant_permission("support", "ticket", "create", "Open and reply to support tickets")

from apps.rbac.registry import platform_permission, tenant_permission

for action in ("view", "create", "edit", "delete"):
    platform_permission("platform", "plan", action, f"{action.title()} subscription plans")
platform_permission("platform", "subscription", "view", "View tenant subscriptions")
platform_permission("platform", "subscription", "edit", "Assign, change or cancel subscriptions")
tenant_permission("tenant", "subscription", "view", "View this store's plan and limits")

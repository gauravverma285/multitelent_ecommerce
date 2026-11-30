from apps.rbac.registry import platform_permission, tenant_permission

for action in ("view", "create", "edit", "delete", "publish"):
    tenant_permission("builder", "page", action, f"{action.title()} store pages")
tenant_permission("builder", "theme", "edit", "Edit and publish the store theme")
tenant_permission("builder", "media", "view", "View uploaded images")
tenant_permission("builder", "media", "create", "Upload images")
tenant_permission("builder", "media", "delete", "Delete uploaded images")
tenant_permission("marketing", "subscriber", "view", "View newsletter subscribers")

for action in ("view", "create", "edit", "delete", "publish"):
    platform_permission("platform", "template", action, f"{action.title()} store templates")
platform_permission("platform", "section", "manage_settings", "Enable or disable section types")

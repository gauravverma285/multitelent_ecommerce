from apps.rbac.registry import platform_permission

for action in ("view", "create", "edit", "delete", "publish"):
    platform_permission("platform", "announcement", action, f"{action.title()} announcements")

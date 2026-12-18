"""Loyalty points (Phase 14, module ``loyalty``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("loyalty", "points", "view", "See customers' loyalty points and history")
tenant_permission(
    "loyalty", "points", "edit", "Add or remove a customer's loyalty points, with a reason"
)
tenant_permission("loyalty", "settings", "manage_settings", "Change the loyalty points rules")

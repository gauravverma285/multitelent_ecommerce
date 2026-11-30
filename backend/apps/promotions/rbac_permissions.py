"""Coupons, promotions and abandoned-cart reminders (Phase 10 marketing)."""

from apps.rbac.registry import tenant_permission

tenant_permission("marketing", "coupon", "view", "View coupons and promotions")
tenant_permission("marketing", "coupon", "create", "Create coupons and promotions")
tenant_permission("marketing", "coupon", "edit", "Change or pause coupons and promotions")
tenant_permission("marketing", "coupon", "delete", "Delete unused coupons")
tenant_permission("marketing", "settings", "manage_settings", "Abandoned cart reminders")

"""Customers (Phase 13: read access through the public API)."""

from apps.rbac.registry import tenant_permission

tenant_permission("customers", "customer", "view", "View customers (names, email, phone)")

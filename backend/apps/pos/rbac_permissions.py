"""Point of sale (Phase 10, module ``pos``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("pos", "sale", "create", "Ring up in-store sales")
tenant_permission("pos", "sale", "view", "View in-store sales and print receipts")

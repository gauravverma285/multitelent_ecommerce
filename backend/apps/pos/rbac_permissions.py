"""Point of sale (Phase 10, module ``pos``)."""

from apps.rbac.registry import tenant_permission

tenant_permission("pos", "sale", "create", "Ring up in-store sales")
tenant_permission("pos", "sale", "view", "View in-store sales and print receipts")
tenant_permission("pos", "shift", "create", "Open and close till shifts, record cash in and out")
tenant_permission("pos", "refund", "create", "Refund in-store sales at the till")
tenant_permission("pos", "settings", "manage_settings", "Change point of sale settings")

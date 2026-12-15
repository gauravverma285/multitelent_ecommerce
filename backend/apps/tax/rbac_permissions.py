"""Tax permissions (fixed action vocabulary of the RBAC registry)."""

from apps.rbac.registry import tenant_permission

tenant_permission("tax", "settings", "manage_settings", "GST registration and invoice numbering")
tenant_permission("tax", "report", "view", "View the GST summary report")

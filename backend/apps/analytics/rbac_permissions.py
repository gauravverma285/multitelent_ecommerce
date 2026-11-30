"""Store analytics and reports (Phase 10). Read-only over orders."""

from apps.rbac.registry import tenant_permission

tenant_permission("analytics", "report", "view", "View sales analytics and reports")
tenant_permission("analytics", "report", "export", "Download reports as CSV")

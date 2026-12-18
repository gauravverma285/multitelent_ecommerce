"""Marketplace permissions for store staff (sellers act only on their own data, without RBAC)."""

from apps.rbac.registry import tenant_permission

tenant_permission("marketplace", "seller", "view", "View sellers and applications")
tenant_permission("marketplace", "seller", "approve", "Approve or reject seller applications")
tenant_permission("marketplace", "seller", "edit", "Suspend or reactivate sellers")
tenant_permission("marketplace", "product", "approve", "Approve or reject seller products")
tenant_permission("marketplace", "commission", "view", "View commission rules")
tenant_permission("marketplace", "commission", "edit", "Change commission rules")
tenant_permission("marketplace", "payout", "view", "View seller payouts")
tenant_permission("marketplace", "payout", "create", "Record seller payouts")
tenant_permission(
    "marketplace", "payout", "approve", "Approve, cancel and retry automatic seller payouts"
)
tenant_permission("marketplace", "settings", "manage_settings", "Turn the marketplace on or off")

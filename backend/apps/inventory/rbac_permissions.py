"""Inventory permissions, expressed with the fixed action vocabulary of the RBAC registry."""

from apps.rbac.registry import tenant_permission

for action in ("view", "create", "edit", "delete"):
    tenant_permission("inventory", "location", action, f"{action.title()} stock locations")
    tenant_permission("inventory", "supplier", action, f"{action.title()} suppliers")
tenant_permission("inventory", "stock", "view", "View stock levels, movements and transfers")
tenant_permission("inventory", "stock", "export", "Export stock movements")
tenant_permission("inventory", "stock", "manage_settings", "Change inventory settings")
tenant_permission("inventory", "adjustment", "create", "Adjust stock, mark damage, write off")
tenant_permission("inventory", "count", "create", "Record stock counts")
tenant_permission("inventory", "transfer", "create", "Create transfers between locations")
tenant_permission("inventory", "transfer", "edit", "Dispatch, receive or cancel transfers")
tenant_permission("inventory", "purchase_order", "view", "View purchase orders")
tenant_permission("inventory", "purchase_order", "create", "Create purchase orders")
tenant_permission("inventory", "purchase_order", "edit", "Edit draft purchase orders")
tenant_permission("inventory", "purchase_order", "approve", "Place or cancel purchase orders")
tenant_permission("inventory", "receipt", "create", "Receive goods against purchase orders")
tenant_permission("inventory", "report", "view", "View inventory valuation and low stock")

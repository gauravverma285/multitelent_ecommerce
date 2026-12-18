"""Order permissions (fixed action vocabulary of the RBAC registry)."""

from apps.rbac.registry import tenant_permission

tenant_permission("orders", "order", "view", "View orders, invoices and packing slips")
tenant_permission("orders", "order", "edit", "Update order status, ship, add notes, cancel")
tenant_permission(
    "orders", "order", "create", "Create orders for customers (phone or email orders)"
)
tenant_permission("orders", "order", "refund", "Refund payments")
tenant_permission("orders", "order", "export", "Export orders")
tenant_permission("orders", "return", "view", "View return requests")
tenant_permission("orders", "return", "approve", "Approve, reject and receive returns")
tenant_permission("orders", "review", "view", "View product reviews")
tenant_permission("orders", "review", "edit", "Hide or publish reviews")
tenant_permission("orders", "settings", "manage_settings", "Shipping fees and return window")
tenant_permission("payments", "settings", "manage_settings", "Payment methods and Razorpay keys")
tenant_permission("payments", "settlement", "view", "Razorpay settlements and reconciliation")

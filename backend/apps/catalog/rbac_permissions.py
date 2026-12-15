from apps.rbac.registry import tenant_permission

for action in ("view", "create", "edit", "delete"):
    tenant_permission("catalog", "category", action, f"{action.title()} categories")
    tenant_permission("catalog", "attribute", action, f"{action.title()} attributes")
for action in ("view", "create", "edit", "delete"):
    tenant_permission("catalog", "product", action, f"{action.title()} products")
tenant_permission("catalog", "product", "publish", "Activate, archive or unpublish products")
tenant_permission("catalog", "product", "export", "Download products as CSV")
tenant_permission("catalog", "product", "import", "Create and update products from a CSV file")

"""Store policy permissions (fixed action vocabulary of the RBAC registry)."""

from apps.rbac.registry import tenant_permission

tenant_permission("policies", "policy", "view", "View store policies (terms, privacy, refunds)")
tenant_permission("policies", "policy", "edit", "Edit store policies")
tenant_permission("policies", "policy", "publish", "Publish or unpublish store policies")

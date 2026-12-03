"""Daily low-stock digest email (one per store, to staff who can view stock)."""

from __future__ import annotations

from apps.accounts.models import PrincipalType, User
from apps.inventory.services import low_stock
from apps.notifications.mail import send_store_mail
from apps.rbac.selectors import has_permission
from apps.tenancy.models import Tenant
from core.tenant_context import rls_bypass, tenant_context


def send_for_current_tenant(tenant: Tenant) -> bool:
    rows = low_stock()
    if not rows:
        return False
    staff = [
        u
        for u in User.objects.filter(
            principal_type=PrincipalType.TENANT_STAFF, status=User.Status.ACTIVE
        )
        if has_permission(u, "inventory.stock.view")
    ]
    if not staff:
        return False
    lines = [
        f"- {r['variant'].product.name} ({r['variant'].sku})"
        f"{' at ' + r['location'].name if r['location'] else ''}: "
        f"{r['available']} available, reorder at {r['reorder_point']}, "
        f"suggested order {r['suggested_quantity']}"
        for r in rows[:100]
    ]
    more = f"\n…and {len(rows) - 100} more." if len(rows) > 100 else ""
    send_store_mail(
        f"{tenant.name}: {len(rows)} item(s) low on stock",
        "These items are at or below their reorder point:\n\n" + "\n".join(lines) + more,
        [u.email for u in staff],
    )
    return True


def send_all() -> int:
    with rls_bypass():
        tenants = list(Tenant.objects.filter(status=Tenant.Status.ACTIVE))
    sent = 0
    for tenant in tenants:
        with tenant_context(tenant):
            sent += int(send_for_current_tenant(tenant))
    return sent

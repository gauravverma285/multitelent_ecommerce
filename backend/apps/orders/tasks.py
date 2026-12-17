from celery import shared_task

from apps.orders.services import cancel_unpaid_orders as _cancel
from core.tasks import TenantTask


@shared_task
def cancel_unpaid_orders() -> int:
    """Every minute (Celery beat): cancel online orders whose stock hold expired unpaid."""
    return _cancel()


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=60)
def send_guest_order_email(self, *, tenant_id: str, order_id: str) -> None:  # type: ignore[no-untyped-def]
    """Phase 11: a guest's order confirmation with the private link to the order.

    The link's key is created here, so it never travels through the message broker.
    """
    from django.conf import settings
    from django.template.loader import render_to_string

    from apps.notifications.mail import send_store_mail
    from apps.orders.models import Order
    from apps.orders.services import issue_guest_email_key
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    assert tenant is not None
    order = Order.objects.filter(pk=order_id, customer__isnull=True).first()
    if order is None or not order.email or not order.guest_token_hash:
        return
    domain = (
        TenantDomain.objects.filter(
            tenant_id=tenant.pk,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )
    if domain is None:
        return
    base = f"{settings.PUBLIC_URL_SCHEME}://{domain}"
    key = issue_guest_email_key(order)
    context = {
        "store": tenant.name,
        "order": order,
        "lines": list(order.lines.all()[:20]),
        "link": f"{base}/order/{order.number}?key={key}",
        "register_link": f"{base}/register",
        "awaiting_payment": order.status == Order.Status.PENDING_PAYMENT,
    }
    try:
        send_store_mail(
            f"Your order {order.number} at {tenant.name}",
            render_to_string("orders/guest_order.txt", context),
            [order.email],
        )
    except Exception as exc:  # pragma: no cover - retried by Celery
        raise self.retry(exc=exc) from exc


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=60)
def send_manual_order_email(self, *, tenant_id: str, order_id: str) -> None:  # type: ignore[no-untyped-def]
    """Phase 12: tell a signed-up customer about an order the store created for them, with the
    link to their account's order page (where they pay, if it is awaiting payment)."""
    from django.conf import settings
    from django.template.loader import render_to_string

    from apps.notifications.mail import send_store_mail
    from apps.orders.models import Order
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    assert tenant is not None
    order = Order.objects.filter(
        pk=order_id, channel=Order.Channel.MANUAL, customer__isnull=False
    ).first()
    if order is None or not order.email:
        return
    domain = (
        TenantDomain.objects.filter(
            tenant_id=tenant.pk,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )
    if domain is None:
        return
    context = {
        "store": tenant.name,
        "order": order,
        "lines": list(order.lines.all()[:20]),
        "link": f"{settings.PUBLIC_URL_SCHEME}://{domain}/account/orders/{order.number}",
        "awaiting_payment": order.status == Order.Status.PENDING_PAYMENT,
    }
    try:
        send_store_mail(
            f"Your order {order.number} at {tenant.name}",
            render_to_string("orders/manual_order.txt", context),
            [order.email],
        )
    except Exception as exc:  # pragma: no cover - retried by Celery
        raise self.retry(exc=exc) from exc


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=60)
def send_balance_reminder_email(self, *, tenant_id: str, order_id: str) -> None:  # type: ignore[no-untyped-def]
    """Phase 12: remind a customer that the balance of their deposit order is due."""
    from django.conf import settings
    from django.template.loader import render_to_string

    from apps.notifications.mail import send_store_mail
    from apps.orders.models import Order
    from apps.orders.services import balance_due, issue_guest_email_key
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    assert tenant is not None
    order = Order.objects.filter(pk=order_id).first()
    inst = balance_due(order) if order is not None else None
    if order is None or inst is None or not order.email:
        return
    domain = (
        TenantDomain.objects.filter(
            tenant_id=tenant.pk,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )
    if domain is None:
        return
    base = f"{settings.PUBLIC_URL_SCHEME}://{domain}"
    if order.customer_id:
        link = f"{base}/account/orders/{order.number}"
    elif order.guest_token_hash:
        link = f"{base}/order/{order.number}?key={issue_guest_email_key(order)}"
    else:
        return
    context = {"store": tenant.name, "order": order, "balance": inst.amount, "link": link}
    try:
        send_store_mail(
            f"{'Price difference' if order.exchange_for_id else 'Balance'} due for your order "
            f"{order.number} at {tenant.name}",
            render_to_string("orders/balance_reminder.txt", context),
            [order.email],
        )
    except Exception as exc:  # pragma: no cover - retried by Celery
        raise self.retry(exc=exc) from exc


@shared_task
def track_courier_shipments() -> int:
    """Every 2 hours (Celery beat): ask couriers about booked parcels that are not delivered,
    returned or cancelled, in every store (Phase 13). Push updates make most of these no-ops."""
    from apps.orders.courier import FINAL, track_open
    from apps.orders.models import Shipment
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant_ids = set(
            Shipment.objects.filter(courier_account__isnull=False)
            .exclude(status__in=FINAL)
            .values_list("tenant_id", flat=True)
        )
        tenants = list(Tenant.objects.filter(pk__in=tenant_ids, status=Tenant.Status.ACTIVE))
    done = 0
    for tenant in tenants:
        with tenant_context(tenant):
            done += track_open()
    return done

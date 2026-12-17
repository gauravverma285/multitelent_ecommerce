"""Store events sent to webhook endpoints, and the hooks the business services call.

``emit`` runs inside the caller's transaction: the event and one delivery per subscribed
endpoint are written with the change itself, and the first attempt is queued on commit. Nothing
is written when the module is off or no active endpoint wants the event.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.tenant_context import require_tenant_id

EVENTS: dict[str, str] = {
    "order.created": "An order was placed (online, by staff, at the till or as an exchange).",
    "order.paid": "An order was paid in full (once per order).",
    "order.shipped": "A shipment was created for an order (once per shipment).",
    "order.delivered": "An order was delivered (once per order).",
    "order.cancelled": "An order was cancelled (once per order).",
    "refund.created": "A refund was issued (once per refund).",
    "product.created": "A product was created.",
    "product.updated": "A product was changed.",
    "stock.low": "A variant's available stock fell to the store's low-stock threshold.",
}
PING = "ping"


def _money(value: Any) -> str:
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


def order_data(order: Any) -> dict[str, Any]:
    return {
        "id": str(order.pk),
        "number": order.number,
        "channel": order.channel,
        "status": order.status,
        "payment_status": order.payment_status,
        "payment_method": order.payment_method,
        "currency": order.currency,
        "subtotal": _money(order.subtotal),
        "discount_total": _money(order.discount_total),
        "shipping_total": _money(order.shipping_total),
        "tax_total": _money(order.tax_total),
        "total": _money(order.total),
        "refunded_total": _money(order.refunded_total),
        "coupon_code": order.coupon_code,
        "customer": {
            "id": str(order.customer_id) if order.customer_id else None,
            "email": order.email,
            "phone": order.phone,
        },
        "shipping_address": order.shipping_address or {},
        "lines": [
            {
                "sku": ln.sku,
                "product_id": str(ln.product_id) if ln.product_id else None,
                "variant_id": str(ln.variant_id) if ln.variant_id else None,
                "name": ln.product_name,
                "variant": ln.variant_label,
                "quantity": ln.quantity,
                "cancelled_quantity": ln.cancelled_quantity,
                "unit_price": _money(ln.unit_price),
                "total": _money(ln.line_total),
            }
            for ln in order.lines.order_by("position", "created_at")
        ],
        "created_at": _iso(order.created_at),
        "paid_at": _iso(order.paid_at),
        "delivered_at": _iso(order.delivered_at),
        "cancelled_at": _iso(order.cancelled_at),
    }


def shipment_data(shipment: Any) -> dict[str, Any]:
    return {
        "id": str(shipment.pk),
        "number": shipment.number,
        "status": shipment.status,
        "carrier": shipment.carrier,
        "tracking_number": shipment.tracking_number,
        "tracking_url": shipment.tracking_url,
        "lines": [
            {"sku": sl.order_line.sku, "quantity": sl.quantity}
            for sl in shipment.lines.select_related("order_line")
        ],
    }


def product_data(product: Any) -> dict[str, Any]:
    return {
        "id": str(product.pk),
        "slug": product.slug,
        "name": product.name,
        "type": product.type,
        "status": product.status,
        "variants": [
            {
                "id": str(v.pk),
                "sku": v.sku,
                "price": _money(v.price),
                "compare_at_price": _money(v.compare_at_price)
                if v.compare_at_price is not None
                else None,
                "is_active": v.is_active,
            }
            for v in product.variants.order_by("position", "created_at")
        ],
        "updated_at": _iso(product.updated_at),
    }


# ---------------------------------------------------------------------------
# Emitting
# ---------------------------------------------------------------------------
def _module_on() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("webhooks")


def _subscribed(event_type: str) -> list[Any]:
    from apps.webhooks.models import WebhookEndpoint

    return [e for e in WebhookEndpoint.objects.filter(is_active=True) if event_type in e.events]


def emit(event_type: str, data: Callable[[], dict[str, Any]], *, key: str = "") -> None:
    """Record ``event_type`` for every subscribed endpoint. ``key`` makes it once only."""
    if event_type not in EVENTS or not _module_on():
        return
    endpoints = _subscribed(event_type)
    if not endpoints:
        return
    from apps.webhooks.models import WebhookDelivery, WebhookEvent

    if key and WebhookEvent.objects.filter(key=key).exists():
        return
    tenant_id = require_tenant_id()
    try:
        with transaction.atomic():
            event = WebhookEvent.objects.create(
                tenant_id=tenant_id, type=event_type, key=key, payload=data()
            )
    except IntegrityError:
        return  # the same once-only event, recorded concurrently
    now = timezone.now()
    deliveries = WebhookDelivery.objects.bulk_create(
        [
            WebhookDelivery(tenant_id=tenant_id, endpoint=e, event=event, next_attempt_at=now)
            for e in endpoints
        ]
    )
    queue_now(tenant_id, [d.pk for d in deliveries])


def queue_now(tenant_id: Any, delivery_ids: list[Any]) -> None:
    from apps.webhooks.tasks import deliver

    ids = [str(i) for i in delivery_ids]
    transaction.on_commit(lambda: deliver.delay(str(tenant_id), ids))


# ---------------------------------------------------------------------------
# Hooks called by the business services
# ---------------------------------------------------------------------------
def on_order_event(order: Any, event: Any) -> None:
    """Called for every order timeline event (orders.services._event)."""
    created = event.kind == "status" and not event.from_status and bool(event.to_status)
    if created:
        emit("order.created", lambda: order_data(order), key=f"order.created:{order.pk}")
    # Paid: on the payment event that completed it, or at creation (till sales are born paid).
    # Never on unrelated later events, so an old order cannot announce itself as newly paid.
    if order.payment_status == "paid" and (event.kind == "payment" or created):
        emit("order.paid", lambda: order_data(order), key=f"order.paid:{order.pk}")
    if event.to_status == "delivered":
        emit("order.delivered", lambda: order_data(order), key=f"order.delivered:{order.pk}")
    if event.to_status == "cancelled":
        emit("order.cancelled", lambda: order_data(order), key=f"order.cancelled:{order.pk}")


def on_shipment(order: Any, shipment: Any) -> None:
    emit(
        "order.shipped",
        lambda: {**order_data(order), "shipment": shipment_data(shipment)},
        key=f"order.shipped:{shipment.pk}",
    )


def on_refund(order: Any, refund: Any) -> None:
    emit(
        "refund.created",
        lambda: {
            "id": str(refund.pk),
            "amount": _money(refund.amount),
            "status": refund.status,
            "reason": refund.reason,
            "manual": refund.manual,
            "order": {"id": str(order.pk), "number": order.number, "currency": order.currency},
        },
        key=f"refund.created:{refund.pk}",
    )


def on_product(product: Any, *, created: bool) -> None:
    emit("product.created" if created else "product.updated", lambda: product_data(product))


def on_stock_change(variant_id: Any, location_id: Any, available_delta: int) -> None:
    """Called after a stock level changes. Fires when total available stock crosses the store's
    low-stock threshold downwards (a restock above it re-arms the alert)."""
    if available_delta >= 0 or not _module_on() or not _subscribed("stock.low"):
        return
    from django.db.models import F, Sum

    from apps.catalog.models import ProductVariant
    from apps.inventory.models import StockLevel
    from apps.inventory.services import _sellable_batch, settings_for_tenant

    variant = ProductVariant.objects.select_related("product").filter(pk=variant_id).first()
    if variant is None or not variant.track_inventory:
        return
    levels = StockLevel.objects.filter(variant_id=variant_id, location__is_active=True).filter(
        _sellable_batch()
    )
    after = levels.aggregate(n=Sum(F("on_hand") - F("reserved")))["n"] or 0
    before = after - available_delta
    threshold = settings_for_tenant().low_stock_threshold
    if before > threshold >= after:
        emit(
            "stock.low",
            lambda: {
                "variant_id": str(variant.pk),
                "sku": variant.sku,
                "product_id": str(variant.product_id),
                "product_name": variant.product.name,
                "available": after,
                "threshold": threshold,
            },
        )

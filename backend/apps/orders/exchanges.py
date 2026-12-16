"""Exchanges (Phase 12): a return settled with replacement items instead of money.

How the money moves:

* On approval the replacement is **reserved and committed first**. If stock is short nothing
  changes. A replacement order is then created (``channel=exchange``,
  ``exchange_for=<original order>``), priced at today's prices, with no shipping charge.
* The value of the returned units (what the customer actually paid for them: net of discounts,
  tax included) becomes an **exchange credit**: an ``exchange credit`` payment on the
  replacement. That much of the original order's payment is set aside (``refundable`` leaves
  it out), so it can never be refunded twice.
* Replacement costs more: the difference is a balance the customer pays (online from the order
  page, or recorded offline by staff). The replacement is not dispatched before it is paid.
* Replacement costs less: the rest of the credit is refunded to the original payment when the
  returned items are received.
* If the exchange is cancelled before the items come back (the customer kept them), the
  replacement is cancelled, its stock goes back and the credit returns to the original order
  without any refund. Once the items are back, refunding the replacement sends the credit part
  back to the original payment.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.catalog.models import Product, ProductVariant
from apps.inventory import services as inventory
from apps.orders import services
from apps.orders.models import (
    Order,
    OrderEvent,
    OrderInstallment,
    OrderLine,
    ReturnRequest,
)
from apps.payments.models import Payment
from apps.tax import services as tax

MAX_ITEMS = 10


def exchange_options(order: Order) -> list[dict[str, Any]]:
    """What the returned items can be exchanged for: the variants of the same products that the
    store still sells online, with today's price and the stock left to sell."""
    from apps.catalog.api import visible_categories, visible_products
    from apps.orders.manual import available_online

    product_ids = order.lines.filter(requires_shipping=True, product__isnull=False).values(
        "product_id"
    )
    products = visible_products(visible_categories()).filter(
        pk__in=product_ids, fulfilment=Product.Fulfilment.PHYSICAL
    )
    rows = list(
        ProductVariant.objects.select_related("product")
        .filter(is_active=True, product__in=products.values("pk"))
        .order_by("product__name", "position", "sku")[:200]
    )
    sums = available_online(rows)
    return [
        {
            "variant": v.pk,
            "product_id": v.product_id,
            "product": v.product.name,
            "label": services._variant_label(v),
            "sku": v.sku,
            "price": v.price,
            "available": sums.get(v.pk, 0) if v.track_inventory else None,
        }
        for v in rows
    ]


def clean_items(order: Order, raw: Any) -> list[dict[str, Any]]:
    """Validate the replacement items asked for: [{"variant": id, "quantity": n}]."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ITEMS:
        raise services.OrderError(
            "invalid",
            "Choose what you would like instead.",
            400,
            {"exchange_items": f"Choose 1 to {MAX_ITEMS} items."},
        )
    allowed = {str(o["variant"]) for o in exchange_options(order)}
    merged: dict[str, int] = {}
    for r in raw:
        r = r if isinstance(r, dict) else {}
        vid, qty = str(r.get("variant") or ""), r.get("quantity")
        if vid not in allowed:
            raise services.OrderError(
                "invalid",
                "That item cannot be chosen for an exchange.",
                400,
                {"exchange_items": "Choose another size or colour of the same product."},
            )
        if not isinstance(qty, int) or not 1 <= qty <= services.MAX_LINE_QUANTITY:
            raise services.OrderError(
                "invalid",
                "Choose a quantity between 1 and 99.",
                400,
                {"exchange_items": "1 to 99."},
            )
        merged[vid] = merged.get(vid, 0) + qty
    return [{"variant": k, "quantity": q} for k, q in merged.items()]


def returned_value(rr: ReturnRequest) -> Decimal:
    """What the customer paid for the returned units (after their share of any discount)."""
    return sum(
        (
            (rl.order_line.net_total * rl.quantity / rl.order_line.quantity).quantize(
                Decimal("0.01")
            )
            for rl in rr.lines.select_related("order_line")
        ),
        Decimal("0.00"),
    )


def credit_payment(order: Order) -> Payment | None:
    return order.payments.filter(method=Payment.Method.CREDIT).first()


def create_replacement(actor: User, rr: ReturnRequest, order: Order) -> Order:
    """Reserve and create the replacement order for an approved exchange. Runs inside the
    approval's transaction: any error leaves nothing behind."""
    items = clean_items(order, rr.exchange_items)
    variants = {
        str(v.pk): v
        for v in ProductVariant.objects.select_related("product").filter(
            pk__in=[i["variant"] for i in items]
        )
    }
    if tax.missing_rates(list({v.product_id: v.product for v in variants.values()}.values())):
        raise services.OrderError(
            "tax_setup", "Set a GST rate on the replacement products before approving.", 409
        )
    value = sum(
        (variants[i["variant"]].price * i["quantity"] for i in items), Decimal("0.00")
    ).quantize(Decimal("0.01"))
    credit = min(returned_value(rr), services.refundable(order))
    if credit <= 0:
        raise services.OrderError(
            "no_credit",
            "Nothing paid is left on these items to put towards an exchange. "
            "Approve it as a refund instead.",
            409,
        )
    if value <= 0:
        raise services.OrderError("invalid", "The replacement has no price.", 400)
    applied = min(credit, value)
    difference = value - applied
    repl = Order.objects.create(
        number=inventory.next_number("ORD"),
        channel=Order.Channel.EXCHANGE,
        exchange_for=order,
        created_by_id=actor.pk,
        customer_id=order.customer_id,
        email=order.email,
        guest_token_hash=order.guest_token_hash,
        guest_email_token_hash=order.guest_email_token_hash,
        phone=order.phone,
        status=Order.Status.PENDING_PAYMENT,
        payment_method=Order.PaymentMethod.RAZORPAY if difference else Order.PaymentMethod.CREDIT,
        payment_status=Order.PaymentStatus.UNPAID,
        currency=order.currency,
        subtotal=value,
        total=value,
        shipping_address=order.shipping_address,
        billing_address=order.billing_address,
        customer_note=f"Exchange for return {rr.number}.",
    )
    for i, item in enumerate(items):
        v = variants[item["variant"]]
        OrderLine.objects.create(
            order=repl,
            product=v.product,
            variant=v,
            product_name=v.product.name,
            variant_label=services._variant_label(v),
            sku=v.sku,
            unit_price=v.price,
            quantity=item["quantity"],
            line_total=v.price * item["quantity"],
            requires_shipping=True,
            position=i,
        )
    try:
        tax.apply_to_order(repl, order.buyer_gstin)
    except tax.TaxError as exc:
        raise services.OrderError(exc.code, exc.detail, exc.status) from exc
    from apps.marketplace.services import split_order

    split_order(repl)
    try:
        inventory.reserve_many(
            services._stock_items([(variants[i["variant"]], i["quantity"]) for i in items]),
            repl.number,
        )
    except inventory.InventoryError as exc:
        raise services.OrderError(
            "out_of_stock", f"Not enough stock for the replacement: {exc.detail}", 409
        ) from exc
    inventory.commit_reservation(repl.number)
    now = timezone.now()
    payment = Payment.objects.create(
        order=repl,
        method=Payment.Method.CREDIT,
        status=Payment.Status.PAID,
        amount=applied,
        currency=repl.currency,
        provider_payment_id=order.number,
        paid_at=now,
    )
    cur = repl.currency
    services._event(
        repl,
        OrderEvent.Kind.STATUS,
        f"Replacement for return {rr.number} of order {order.number}.",
        actor=actor,
        to_status=repl.status,
    )
    services._event(
        repl,
        OrderEvent.Kind.PAYMENT,
        f"Exchange credit of {cur} {applied} from order {order.number}.",
        actor=actor,
    )
    if difference:
        OrderInstallment.objects.create(
            order=repl,
            kind=OrderInstallment.Kind.DEPOSIT,
            amount=applied,
            status=OrderInstallment.Status.PAID,
            payment=payment,
            paid_at=now,
        )
        OrderInstallment.objects.create(
            order=repl, kind=OrderInstallment.Kind.BALANCE, amount=difference
        )
        repl.payment_status = Order.PaymentStatus.PARTIALLY_PAID
        services._confirm(
            repl, f"Replacement confirmed. {cur} {difference} to pay before it is dispatched."
        )
    else:
        repl.payment_status, repl.paid_at = Order.PaymentStatus.PAID, now
        services._confirm(repl, "Replacement confirmed (paid with the exchange credit).")
    rr.replacement_order, rr.exchange_credit = repl, credit
    extra = (
        f" {cur} {difference} to pay for the difference."
        if difference
        else (
            f" {cur} {credit - applied} will be refunded when the items are received."
            if credit > applied
            else ""
        )
    )
    services._event(
        order,
        OrderEvent.Kind.RETURN,
        f"Exchange approved for return {rr.number}: replacement order {repl.number}.{extra}",
        actor=actor,
        push="returns",
    )
    audit.record(
        "orders.exchange_created",
        actor=actor,
        target=order,
        changes={"return": rr.number, "replacement": repl.number, "credit": str(credit)},
    )
    if difference and (repl.customer_id or repl.guest_email_token_hash):
        from apps.orders.tasks import send_balance_reminder_email

        tenant_id, order_id = str(repl.tenant_id), str(repl.pk)
        transaction.on_commit(
            lambda: send_balance_reminder_email.delay(tenant_id=tenant_id, order_id=order_id)
        )
    return repl


def settle_on_receipt(actor: User, rr: ReturnRequest, order: Order) -> None:
    """The returned items are back: refund whatever credit the replacement did not use."""
    repl = rr.replacement_order
    payment = credit_payment(repl) if repl is not None else None
    applied = payment.amount if payment is not None else Decimal("0.00")
    extra = (rr.exchange_credit or Decimal("0.00")) - applied
    if extra > 0:
        done = services.refund_paid(order, extra, f"Exchange {rr.number}: difference", actor)
        rr.refund_amount = done
    rr.status = ReturnRequest.Status.EXCHANGED


def on_replacement_cancelled(actor: User | None, repl: Order) -> None:
    """The replacement was cancelled before the returned items came back: the exchange is off.
    (Its credit was already given back to the original order without a refund.)"""
    rr = ReturnRequest.objects.select_for_update().filter(replacement_order=repl).first()
    if rr is None or rr.status != ReturnRequest.Status.APPROVED:
        return
    rr.status = ReturnRequest.Status.CANCELLED
    rr.save(update_fields=["status", "updated_at"])
    services._event(
        rr.order,
        OrderEvent.Kind.RETURN,
        f"Exchange for return {rr.number} cancelled; replacement {repl.number} cancelled.",
        actor=actor,
        push="returns",
    )


@transaction.atomic
def cancel_exchange(actor: User, rr: ReturnRequest, reason: str = "") -> ReturnRequest:
    """Staff call off an approved exchange (for example, the items never came back)."""
    rr = ReturnRequest.objects.select_for_update().get(pk=rr.pk)
    if (
        rr.resolution != ReturnRequest.Resolution.EXCHANGE
        or rr.status != ReturnRequest.Status.APPROVED
        or rr.replacement_order is None
    ):
        raise services.OrderError(
            "bad_status",
            "Only an approved exchange that is not received yet can be cancelled.",
            409,
        )
    note = services._text(reason, "reason", max_length=200) or "Exchange cancelled."
    services.cancel_order(actor, rr.replacement_order, note)
    rr.refresh_from_db()
    return rr

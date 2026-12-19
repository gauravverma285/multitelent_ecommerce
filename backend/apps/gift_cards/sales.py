"""Selling gift cards on the storefront (Phase 14, module ``gift_cards``).

* A signed-in customer buys a card: an order on channel ``gift_card`` with one line (no product,
  no shipping, no GST snapshot, so no tax invoice number), paid online only. Neither COD nor
  gift cards can pay for a gift card.
* When the order is paid the card is issued (``on_order_paid``, from ``orders.services._confirm``)
  and emailed at once or on the chosen date. The order stays *confirmed* until the email has
  gone, then becomes *delivered* (``on_card_sent``).
* Cancelling the order (only possible before the card is sent) cancels the card.
* After the card is sent, only staff can refund, and only up to its unused balance; the
  refunded value is taken off the card, which is then disabled.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.gift_cards import services
from apps.gift_cards.models import GiftCard, GiftCardEntry, GiftCardPurchase
from apps.gift_cards.services import GiftCardError


def available() -> bool:
    return services.enabled() and services.get_settings().sell_online


def _amount(raw: Any, s: Any, errors: dict[str, str]) -> Decimal | None:
    value = services._money(raw, "amount", errors)
    if value is None:
        return None
    presets = {Decimal(str(a)).quantize(services.CENT) for a in s.preset_amounts}
    if value in presets:
        return value
    if s.allow_custom and s.custom_min <= value <= s.custom_max:
        return value
    if s.allow_custom:
        errors["amount"] = f"Choose an amount from ₹{s.custom_min:,.0f} to ₹{s.custom_max:,.0f}."
    else:
        errors["amount"] = "Choose one of the amounts shown."
    return None


def purchase(customer: User, data: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """Create the gift card order and start its online payment. Returns the order and the
    payment parameters for Checkout."""
    from apps.inventory import services as inventory
    from apps.orders import services as orders
    from apps.orders.models import Order, OrderEvent, OrderLine
    from apps.payments import services as payments
    from apps.payments.gateway import GatewayError
    from core.tenant_context import current_tenant

    if not available():
        raise GiftCardError("not_available", "This store does not sell gift cards online.", 404)
    s = services.get_settings()
    if not payments.online_payments_available(payments.settings_for_tenant()):
        raise GiftCardError(
            "online_unavailable", "Gift cards can be bought only with online payment.", 409
        )
    errors: dict[str, str] = {}
    amount = _amount(data.get("amount"), s, errors)
    name = services._text(data.get("recipient_name"), 120)
    email = services._text(data.get("recipient_email"), 254).lower()
    if not name:
        errors["recipient_name"] = "Who is it for?"
    try:
        validate_email(email)
    except ValidationError:
        errors["recipient_email"] = "Enter the recipient's email address."
    send_at = services._when(data.get("send_on") or data.get("send_at"), errors)
    if errors:
        raise GiftCardError("invalid", "Check the highlighted fields.", 400, errors)
    assert amount is not None
    with transaction.atomic():
        ttl = timedelta(minutes=inventory.settings_for_tenant().reservation_minutes)
        order = Order.objects.create(
            number=inventory.next_number("ORD"),
            channel=Order.Channel.GIFT_CARD,
            customer=customer,
            email=customer.email,
            phone=getattr(customer, "phone", "") or "",
            status=Order.Status.PENDING_PAYMENT,
            payment_method=Order.PaymentMethod.RAZORPAY,
            payment_status=Order.PaymentStatus.UNPAID,
            currency=current_tenant().default_currency,  # type: ignore[union-attr]
            subtotal=amount,
            total=amount,
            shipping_address={},
            billing_address={"full_name": f"{customer.first_name} {customer.last_name}".strip()},
            reservation_expires_at=timezone.now() + ttl,
        )
        OrderLine.objects.create(
            order=order,
            product_name="Gift card",
            variant_label=f"For {name}",
            sku="GIFT-CARD",
            unit_price=amount,
            quantity=1,
            line_total=amount,
            requires_shipping=False,
            position=0,
        )
        GiftCardPurchase.objects.create(
            order=order,
            amount=amount,
            recipient_name=name,
            recipient_email=email,
            sender_name=services._text(data.get("sender_name"), 120)
            or f"{customer.first_name}".strip(),
            message=services._text(data.get("message"), 500),
            send_at=send_at,
        )
        orders._event(
            order,
            OrderEvent.Kind.STATUS,
            f"Gift card of {order.currency} {amount} for {name} ordered.",
            to_status=order.status,
        )
    try:
        params = orders.start_online_payment(order)
    except (GatewayError, payments.PaymentError) as exc:
        orders.cancel_order(None, order, "Payment could not be started.", release_only=True)
        raise GiftCardError(
            "gateway_error", "Online payment could not be started. Please try again.", 502
        ) from exc
    from apps.audit import services as audit

    audit.record(
        "gift_cards.purchase", actor=customer, target=order, changes={"amount": str(amount)}
    )
    return order, params


def on_order_paid(order: Any) -> None:
    """Issue the bought card (once). Called inside the payment transaction."""
    p = GiftCardPurchase.objects.select_for_update().filter(order=order).first()
    if p is None or p.card_id:
        return
    card, _code = services.issue(
        None,
        {
            "amount": p.amount,
            "recipient_name": p.recipient_name,
            "recipient_email": p.recipient_email,
            "sender_name": p.sender_name,
            "sender_email": order.email,
            "message": p.message,
            "send_at": p.send_at if p.send_at and p.send_at > timezone.now() else None,
            "note": f"Bought on order {order.number}",
        },
        order=order,
    )
    p.card = card
    p.save(update_fields=["card", "updated_at"])


def on_card_sent(card: GiftCard) -> None:
    """The card's email went out: its order is delivered."""
    from apps.orders import services as orders
    from apps.orders.models import Order, OrderEvent

    if not card.order_id:
        return
    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=card.order_id)
        if order.status != Order.Status.CONFIRMED:
            return
        previous = order.status
        order.status, order.delivered_at = Order.Status.DELIVERED, timezone.now()
        order.save(update_fields=["status", "delivered_at", "updated_at"])
        orders._event(
            order,
            OrderEvent.Kind.STATUS,
            f"Gift card emailed to {card.recipient_email}.",
            from_status=previous,
            to_status=order.status,
        )


def on_order_cancelled(order: Any, actor: Any = None) -> None:
    """The order was cancelled before the card was sent: the card is cancelled with it."""
    p = GiftCardPurchase.objects.filter(order=order).select_related("card").first()
    if p is None or p.card is None:
        return
    card = GiftCard.objects.select_for_update().get(pk=p.card_id)
    left = card.balance
    card.balance = Decimal("0.00")
    card.status = GiftCard.Status.DISABLED
    card.save(update_fields=["balance", "status", "updated_at"])
    if left:
        services._entry(
            card,
            GiftCardEntry.Kind.ADJUST,
            -left,
            order=order,
            note=f"Cancelled with order {order.number}",
            actor=actor,
        )


def refundable_value(order: Any) -> Decimal | None:
    """For a gift card sale: what staff may still refund (the card's unused balance, or the
    whole order before the card exists). None for other orders."""
    from apps.orders.models import Order

    if order.channel != Order.Channel.GIFT_CARD:
        return None
    p = GiftCardPurchase.objects.filter(order=order).select_related("card").first()
    if p is None or p.card is None:
        return order.total
    return p.card.balance if p.card.status != GiftCard.Status.EXPIRED else Decimal("0.00")


def on_sale_refunded(order: Any, amount: Decimal, actor: Any) -> None:
    """Staff refunded a sent card: take the value off and disable it."""
    p = GiftCardPurchase.objects.filter(order=order).first()
    if p is None or p.card_id is None:
        return
    card = GiftCard.objects.select_for_update().get(pk=p.card_id)
    take = min(amount, card.balance)
    card.balance -= take
    card.status = GiftCard.Status.DISABLED
    card.save(update_fields=["balance", "status", "updated_at"])
    services._entry(
        card,
        GiftCardEntry.Kind.ADJUST,
        -take,
        order=order,
        note=f"Refunded to the buyer (order {order.number})",
        actor=actor,
    )

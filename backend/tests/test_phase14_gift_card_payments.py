"""Phase 14 step 4: paying with gift cards, and selling them on the storefront."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.utils import timezone

from apps.gift_cards import services
from apps.gift_cards.models import CartGiftCard, GiftCard, GiftCardPurchase
from apps.loyalty.models import PointsEntry
from apps.orders.models import Order
from core.tenant_context import tenant_context

from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase11_gst import enable_gst, set_rate
from .test_phase13_couriers import enable
from .test_phase14_loyalty import staff_user

pytestmark = pytest.mark.django_db


def on(tenant, make_plan, modules=("gift_cards",)):
    enable(tenant, make_plan, modules=modules, name="giftpay")


def card(tenant, amount, days=365, **extra) -> tuple[GiftCard, str]:
    with tenant_context(tenant.tenant):
        c, code = services.issue(staff_user(tenant), {"amount": str(amount), **extra})
        if days != 365:
            GiftCard.objects.filter(pk=c.pk).update(
                expires_on=timezone.localdate() + timedelta(days=days)
            )
        return c, code


def balance_of(tenant, c) -> Decimal:
    with tenant_context(tenant.tenant):
        return GiftCard.objects.get(pk=c.pk).balance


def use(client, token, code):
    return store(client, "post", "/cart/gift-cards", token, {"code": code})


def pay_online(client, token, number):
    sim = store(client, "post", f"/account/orders/{number}/simulate-payment", token).json()
    v = store(client, "post", f"/account/orders/{number}/verify-payment", token, sim)
    assert v.status_code == 200, v.json()
    return v.json()


def test_cards_cover_the_whole_order(client, shop, tenant_a, make_plan, make_customer) -> None:
    on(tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    later, later_code = card(tenant_a, 300, days=300)
    sooner, sooner_code = card(tenant_a, 400, days=30)
    add(client, token, shop["variant"], 2)  # 500 + 50 shipping
    assert use(client, token, later_code.lower()).status_code == 200
    cart = use(client, token, sooner_code).json()
    # The card that expires first pays first; the order total is unchanged (a payment).
    assert [(g["last4"], g["applied"]) for g in cart["gift_cards"]] == [
        (sooner_code[-4:], "400.00"),
        (later_code[-4:], "150.00"),
    ]
    assert (cart["total"], cart["gift_card_total"], cart["amount_due"]) == (
        "550.00",
        "550.00",
        "0.00",
    )
    r = checkout(client, token, "gift_card")
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    assert (order["status"], order["payment_status"], order["payment_method"]) == (
        "confirmed",
        "paid",
        "gift_card",
    )
    assert sorted((g["last4"], g["amount"]) for g in order["gift_cards"]) == sorted(
        [(sooner_code[-4:], "400.00"), (later_code[-4:], "150.00")]
    )
    assert balance_of(tenant_a, sooner) == 0 and balance_of(tenant_a, later) == Decimal("150")
    with tenant_context(tenant_a.tenant):
        assert CartGiftCard.objects.count() == 0
        o = Order.objects.get(pk=order["id"])
        assert o.payments.filter(method="gift_card", status="paid").count() == 2
        assert o.total == Decimal("550.00")
    assert store(client, "get", "/cart", token).json()["item_count"] == 0


def test_the_rest_online_then_refunds_newest_first(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    staff = shop["staff"]
    token = customer(client, make_customer, tenant_a)
    c, code = card(tenant_a, 200)
    add(client, token, shop["variant"], 2)
    use(client, token, code)
    # Not covered: "gift card" alone is refused.
    r = checkout(client, token, "gift_card")
    assert r.status_code == 409 and r.json()["code"] == "gift_cards_short"
    r = checkout(client, token, "razorpay")
    assert r.status_code == 201, r.json()
    assert r.json()["payment"]["amount"] == 35000  # 550 - 200, in paise
    assert r.json()["order"]["amount_to_pay"] == "350.00"
    assert balance_of(tenant_a, c) == 0  # held by the order while it waits for payment
    number, oid = r.json()["order"]["number"], r.json()["order"]["id"]
    body = pay_online(client, token, number)
    assert (body["status"], body["payment_status"]) == ("confirmed", "paid")

    # 400 back: the online payment (newest) first, then 50 to the card.
    r = call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "400", "reason": "Sorry"})
    assert r.status_code == 200, r.json()
    assert r.json()["refunded_total"] == "400.00"
    assert balance_of(tenant_a, c) == Decimal("50")
    events = [e["message"] for e in r.json()["events"]]
    assert any(f"put back on gift card ending {code[-4:]}" in m for m in events)


def test_the_rest_cash_on_delivery_and_a_cancel_restores_the_card(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    c, code = card(tenant_a, 200)
    add(client, token, shop["variant"], 2)
    use(client, token, code)
    r = checkout(client, token, "cod")
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    with tenant_context(tenant_a.tenant):
        o = Order.objects.get(pk=order["id"])
        assert o.payments.get(method="cod").amount == Decimal("350.00")  # cash for the rest
    assert balance_of(tenant_a, c) == 0
    r = store(client, "post", f"/account/orders/{order['number']}/cancel", token, {"reason": "x"})
    assert r.status_code == 200, r.json()
    assert balance_of(tenant_a, c) == Decimal("200")
    with tenant_context(tenant_a.tenant):
        kinds = list(GiftCard.objects.get(pk=c.pk).entries.values_list("kind", flat=True))
        assert kinds == ["refund", "redeem", "issue"]


def test_a_partial_refund_goes_back_to_the_card(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    c, code = card(tenant_a, 1000)
    add(client, token, shop["variant"], 2)
    use(client, token, code)
    oid = checkout(client, token, "cod").json()["order"]["id"]  # covered: paid by the card
    assert balance_of(tenant_a, c) == Decimal("450")
    r = call(
        client, "post", f"/orders/{oid}/refund", shop["staff"], {"amount": "100", "reason": "x"}
    )
    assert r.status_code == 200, r.json()
    assert balance_of(tenant_a, c) == Decimal("550")
    assert r.json()["gift_cards"] == [
        {"last4": code[-4:], "amount": "550.00", "refunded": "100.00"}
    ]


def test_cards_that_cannot_pay_are_refused(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)
    r = use(client, token, "AAAA-BBBB-CCCC-DDDD")
    assert r.status_code == 400
    assert r.json()["fields"]["code"] == ["We couldn't find a gift card with that code."]
    _expired, expired_code = card(tenant_a, 100, days=-1)
    r = use(client, token, expired_code)
    assert r.json()["fields"]["code"] == ["This gift card has expired."]
    disabled, disabled_code = card(tenant_a, 100)
    with tenant_context(tenant_a.tenant):
        services.set_active(staff_user(tenant_a), disabled, False)
    r = use(client, token, disabled_code)
    assert r.json()["fields"]["code"] == ["This gift card has been disabled by the store."]

    # Applied, then disabled before checkout: the order is refused, never paid silently.
    good, good_code = card(tenant_a, 100)
    assert use(client, token, good_code).status_code == 200
    with tenant_context(tenant_a.tenant):
        services.set_active(staff_user(tenant_a), good, False)
    cart = store(client, "get", "/cart", token).json()
    assert cart["gift_cards"][0]["problem"] == "This gift card has been disabled by the store."
    assert cart["amount_due"] == cart["total"]
    r = checkout(client, token, "cod")
    assert r.status_code == 409 and r.json()["code"] == "card_unusable"
    assert balance_of(tenant_a, good) == Decimal("100")
    cart = store(client, "delete", f"/cart/gift-cards/{good.pk}", token).json()
    assert cart["gift_cards"] == []

    # Wrong codes are also counted per cart: the 6th wrong code from one cart is refused.
    for _ in range(4):
        assert use(client, token, "AAAA-BBBB-CCCC-DDDE").status_code == 400
    r = use(client, token, "AAAA-BBBB-CCCC-DDDF")
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts"


def _sell(client, staff, **settings):
    r = call(client, "patch", "/gift-cards/settings", staff, {"sell_online": True, **settings})
    assert r.status_code == 200, r.json()


def _buy(client, token, **body):
    data = {"amount": "1000", "recipient_name": "Meera", "recipient_email": "meera@example.com"}
    data.update(body)
    return store(client, "post", "/gift-cards/purchase", token, data)


def test_buying_a_card_issues_it_once_paid(
    client,
    shop,
    tenant_a,
    make_plan,
    make_customer,
    django_capture_on_commit_callbacks,
) -> None:
    on(tenant_a, make_plan, modules=("gift_cards", "loyalty"))
    staff = shop["staff"]
    call(client, "patch", "/loyalty/settings", staff, {"points_per_100": "5"})
    enable_gst(client, staff)
    set_rate(client, staff, shop["product"], "12")
    assert store(client, "get", "/gift-cards").json()["available"] is False
    _sell(client, staff)
    shop_page = store(client, "get", "/gift-cards").json()
    assert shop_page["available"] is True and shop_page["preset_amounts"][0] == "500.00"
    assert _buy(client, None).status_code == 401  # guests cannot buy
    token = customer(client, make_customer, tenant_a)
    r = _buy(client, token, amount="50")
    assert r.status_code == 400 and "₹100 to ₹10,000" in r.json()["fields"]["amount"][0]

    r = _buy(client, token, sender_name="Ishaan", message="Happy Diwali!")
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    assert r.json()["payment"]["amount"] == 100000
    assert (order["status"], order["shipping_total"], order["tax_total"]) == (
        "pending_payment",
        "0.00",
        "0.00",
    )
    with tenant_context(tenant_a.tenant):
        assert GiftCardPurchase.objects.get(order_id=order["id"]).card is None  # not paid yet
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        body = pay_online(client, token, order["number"])
    assert body["payment_status"] == "paid"
    with tenant_context(tenant_a.tenant):
        p = GiftCardPurchase.objects.select_related("card").get(order_id=order["id"])
        c = p.card
        assert c is not None and c.balance == Decimal("1000.00") and c.order_id == p.order_id
        assert c.sender_email == "buyer@example.com" and c.sent_at is not None
        o = Order.objects.get(pk=order["id"])
        # Delivered once emailed; a receipt, never a GST invoice; no points for buying a card.
        assert o.status == "delivered" and o.channel == "gift_card"
        assert (o.seller_gstin, o.invoice_number) == ("", "")
        assert not PointsEntry.objects.filter(order=o).exists()
    assert [m.to for m in mail.outbox] == [["meera@example.com"], ["buyer@example.com"]]
    assert "Happy Diwali!" in mail.outbox[0].body and "Ishaan sent you" in mail.outbox[0].subject

    # The GST report leaves the sale out.
    from apps.analytics.services import gst_summary, parse_range

    today = timezone.localdate().isoformat()
    with tenant_context(tenant_a.tenant):
        assert gst_summary(parse_range(today, today)) == []


def test_scheduled_card_cancel_and_staff_refund_of_a_sent_card(
    client,
    shop,
    tenant_a,
    make_plan,
    make_customer,
    django_capture_on_commit_callbacks,
) -> None:
    on(tenant_a, make_plan)
    staff = shop["staff"]
    _sell(client, staff)
    token = customer(client, make_customer, tenant_a)
    send_on = (timezone.localdate() + timedelta(days=5)).isoformat()
    first = _buy(client, token, send_on=send_on).json()["order"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        pay_online(client, token, first["number"])
    assert mail.outbox == []  # scheduled
    with tenant_context(tenant_a.tenant):
        c1 = GiftCardPurchase.objects.get(order_id=first["id"]).card
        assert c1.send_at is not None and c1.sent_at is None
        assert Order.objects.get(pk=first["id"]).status == "confirmed"
    # Cancelled before it is sent: refunded, and the card is cancelled with it.
    r = store(client, "post", f"/account/orders/{first['number']}/cancel", token, {"reason": "x"})
    assert r.status_code == 200 and r.json()["payment_status"] == "refunded"
    with tenant_context(tenant_a.tenant):
        c1.refresh_from_db()
        assert (c1.status, c1.balance) == ("disabled", Decimal("0.00"))

    # A sent card that was partly used: staff refund at most what is left, and it is disabled.
    second = _buy(client, token).json()["order"]
    with django_capture_on_commit_callbacks(execute=True):
        pay_online(client, token, second["number"])
    with tenant_context(tenant_a.tenant):
        c2 = GiftCardPurchase.objects.get(order_id=second["id"]).card
    other = customer(client, make_customer, tenant_a, "friend@example.com")
    add(client, other, shop["variant"], 1)  # 250 + 50
    store(client, "post", "/cart/gift-cards", other, {"code": services.display(_code(c2))})
    assert checkout(client, other, "cod").status_code == 201
    assert balance_of(tenant_a, c2) == Decimal("700")
    r = call(
        client, "post", f"/orders/{second['id']}/refund", staff, {"amount": "800", "reason": "x"}
    )
    assert r.status_code == 400
    r = call(
        client, "post", f"/orders/{second['id']}/refund", staff, {"amount": "700", "reason": "x"}
    )
    assert r.status_code == 200, r.json()
    with tenant_context(tenant_a.tenant):
        c2.refresh_from_db()
        assert (c2.status, c2.balance) == ("disabled", Decimal("0.00"))
    # Customers cannot cancel a delivered gift card order.
    r = store(client, "post", f"/account/orders/{second['number']}/cancel", token, {"reason": "x"})
    assert r.status_code == 409


def _code(c: GiftCard) -> str:
    with tenant_context(c.tenant):
        return services.reveal(c)

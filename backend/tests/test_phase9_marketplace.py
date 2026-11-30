"""Phase 9: seller marketplace (gating, applications, isolation, commission, split orders,
seller fulfilment, earnings ledger, payouts, seller reviews) and logistics (zones, labels)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.marketplace import services as mp
from apps.marketplace.models import LedgerEntry, Seller
from core.tenant_context import tenant_context

from .conftest import PASSWORD, bearer, host, login
from .test_phase5_catalog import call, make_cat
from .test_phase8_orders import ADDRESS, add, checkout, customer, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
SP = "/api/v1/seller"


def seller_call(client, method, path, token, data=None, slug="alpha", fmt="json"):
    kwargs = {"format": fmt} if method != "get" and fmt else {}
    return getattr(client, method)(
        f"{SP}{path}",
        data if data is not None else {},
        HTTP_HOST=host(slug),
        **kwargs,
        **bearer(token),
    )


def application(name="Craft House", email="craft@example.com", **over):
    body = {
        "business_name": f"{name} Pvt Ltd",
        "display_name": name,
        "contact_name": "Meera Iyer",
        "email": email,
        "phone": "9812345678",
        "gstin": "29ABCDE1234F1Z5",
        "pan": "ABCDE1234F",
        "description": "Handmade pottery.",
        "pickup_address": {
            "full_name": "Meera Iyer",
            "phone": "9812345678",
            "line1": "4 Potters Lane",
            "city": "Mysuru",
            "state": "Karnataka",
            "postal_code": "570001",
        },
        "bank_account_name": "Craft House",
        "bank_ifsc": "HDFC0001234",
        "bank_account_number": "123456789012",
    }
    body.update(over)
    return body


def enable_module(tenant, make_plan, modules=("multivendor",)):
    from apps.modules.services import set_module_enabled
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant.tenant, make_plan("market", modules=modules))
    with tenant_context(tenant.tenant):
        set_module_enabled("multivendor", True)


def onboard(client, staff, tenant, name="Craft House", email="craft@example.com", **over):
    """Apply on the storefront, approve in admin, set a password and sign in as the seller."""
    r = store(client, "post", "/sellers/apply", None, application(name, email, **over))
    assert r.status_code == 201, r.json()
    sellers = call(client, "get", "/marketplace/sellers?status=pending", staff).json()["results"]
    sid = next(s["id"] for s in sellers if s["email"] == email)
    r = call(client, "post", f"/marketplace/sellers/{sid}/approve", staff)
    assert r.status_code == 200 and r.json()["status"] == "approved", r.json()
    with tenant_context(tenant.tenant):
        user = User.objects.get(principal_type=PrincipalType.SELLER, email=email)
        user.set_password(PASSWORD)
        user.save()
    r = login(client, prefix=SP, host_name=host("alpha"), email=email)
    assert r.status_code == 200, r.json()
    return {"id": sid, "token": r.json()["access_token"]}


def seller_product(client, token, name="Vase", price="1000", stock=5, **over):
    body = {
        "name": name,
        "type": "simple",
        "fulfilment": "physical",
        "status": "active",
        "variants": [{"sku": f"{name[:3].upper()}-S", "price": price, "weight_grams": 800}],
        **over,
    }
    r = seller_call(client, "post", "/products", token, body)
    assert r.status_code == 201, r.json()
    product = r.json()
    if stock:
        vid = product["variants"][0]["id"]
        s = seller_call(
            client,
            "post",
            "/stock",
            token,
            {"variant": vid, "quantity_change": stock, "reason": "found"},
        )
        assert s.status_code == 201, s.json()
    return product


def edit(product, name):
    v = product["variants"][0]
    return {
        "name": name,
        "type": "simple",
        "fulfilment": "physical",
        "status": "active",
        "variants": [{"id": v["id"], "sku": v["sku"], "price": v["price"]}],
    }


@pytest.fixture
def market(client, shop, tenant_a, make_plan):  # noqa: F811
    enable_module(tenant_a, make_plan)
    r = call(client, "patch", "/marketplace/settings", shop["staff"], {"enabled": True})
    assert r.status_code == 200 and r.json()["enabled"] is True, r.json()
    return shop


# ---------------------------------------------------------------------------
# Gating
# ---------------------------------------------------------------------------
def test_marketplace_is_off_until_module_and_switch_are_on(
    client,
    shop,  # noqa: F811
    tenant_a,
    make_plan,
) -> None:
    staff = shop["staff"]
    assert store(client, "get", "/marketplace", None).json() == {"enabled": False}
    assert store(client, "post", "/sellers/apply", None, application()).status_code == 404
    assert call(client, "get", "/marketplace/sellers", staff).status_code == 404
    off = call(client, "patch", "/marketplace/settings", staff, {"enabled": True})
    assert off.status_code == 409 and off.json()["code"] == "module_disabled"

    # A plan without the module cannot enable it.
    from apps.modules.services import ModuleNotEntitled, set_module_enabled
    from apps.subscriptions.services import assign_plan

    assign_plan(tenant_a.tenant, make_plan("basic"))
    with tenant_context(tenant_a.tenant), pytest.raises(ModuleNotEntitled):
        set_module_enabled("multivendor", True)

    enable_module(tenant_a, make_plan)
    # Module on, marketplace switch still off: still nothing public.
    assert store(client, "get", "/marketplace", None).json() == {"enabled": False}
    settings = call(client, "get", "/marketplace/settings", staff).json()
    assert settings["module_enabled"] is True and settings["enabled"] is False
    assert (
        call(client, "patch", "/marketplace/settings", staff, {"enabled": True}).status_code == 200
    )
    assert store(client, "get", "/marketplace", None).json() == {"enabled": True}
    bad = call(client, "patch", "/marketplace/settings", staff, {"default_commission_value": "150"})
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# Applications and seller accounts
# ---------------------------------------------------------------------------
def test_application_validation_and_approval_invites_seller(
    client, market, tenant_a, django_capture_on_commit_callbacks
) -> None:
    staff = market["staff"]
    bad = store(
        client,
        "post",
        "/sellers/apply",
        None,
        application(pan="BAD", bank_ifsc="X", gstin="29ZZZZZ1234F1Z5", phone="12"),
    )
    assert bad.status_code == 400
    assert {"pan", "bank_ifsc", "phone"} <= set(bad.json()["fields"])
    mismatch = store(client, "post", "/sellers/apply", None, application(gstin="29PQRST1234F1Z5"))
    assert mismatch.status_code == 400 and "gstin" in mismatch.json()["fields"]

    assert store(client, "post", "/sellers/apply", None, application()).status_code == 201
    dup = store(client, "post", "/sellers/apply", None, application())
    assert dup.status_code == 409

    listed = call(client, "get", "/marketplace/sellers", staff).json()["results"][0]
    assert listed["status"] == "pending" and listed["bank_account"] == "•••• 9012"
    assert "123456789012" not in str(listed)
    with tenant_context(tenant_a.tenant):
        raw = Seller.objects.get(pk=listed["id"]).bank_account_number_enc
    assert "123456789012" not in raw  # encrypted at rest

    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", f"/marketplace/sellers/{listed['id']}/approve", staff)
    assert r.status_code == 200 and r.json()["slug"] == "craft-house"
    assert len(mail.outbox) == 1 and "approved" in mail.outbox[0].subject
    assert "/seller/reset-password?token=" in mail.outbox[0].body
    assert (
        call(client, "post", f"/marketplace/sellers/{listed['id']}/approve", staff).status_code
        == 409
    )
    with tenant_context(tenant_a.tenant):
        seller = Seller.objects.select_related("user", "location").get(pk=listed["id"])
        assert seller.user.principal_type == PrincipalType.SELLER
        assert not seller.user.has_usable_password()
        assert seller.location.type == "seller" and seller.location.seller_id == seller.pk

    # Rejecting an application.
    store(client, "post", "/sellers/apply", None, application("Other", "other@example.com"))
    other = call(client, "get", "/marketplace/sellers?status=pending", staff).json()["results"][0]
    r = call(
        client,
        "post",
        f"/marketplace/sellers/{other['id']}/reject",
        staff,
        {"reason": "Incomplete KYC"},
    )
    assert r.json()["status"] == "rejected" and r.json()["rejection_reason"] == "Incomplete KYC"


def test_seller_realm_isolation_and_suspension(client, market, tenant_a, make_customer) -> None:
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    b = onboard(
        client, staff, tenant_a, "Loom Works", "loom@example.com", gstin="", pan="PQRST1234K"
    )
    me = seller_call(client, "get", "/auth/me", a["token"]).json()
    assert me["user"]["email"] == "craft@example.com" if "user" in me else me["email"]

    # Tokens are realm-bound: staff tokens do not work on the seller API and vice versa.
    assert seller_call(client, "get", "/profile", staff).status_code in (401, 403)
    assert call(client, "get", "/catalog/products", a["token"]).status_code in (401, 403)
    shopper = customer(client, make_customer, tenant_a)
    assert seller_call(client, "get", "/profile", shopper).status_code in (401, 403)

    pa = seller_product(client, a["token"])
    pb = seller_product(client, b["token"], name="Rug")
    # A seller only sees and edits their own products and stock.
    mine = seller_call(client, "get", "/products", a["token"]).json()["results"]
    assert [p["id"] for p in mine] == [pa["id"]]
    assert seller_call(client, "get", f"/products/{pb['id']}", a["token"]).status_code == 404
    assert (
        seller_call(client, "put", f"/products/{pb['id']}", a["token"], edit(pb, "x")).status_code
        == 404
    )
    steal = seller_call(
        client,
        "post",
        "/stock",
        a["token"],
        {"variant": pb["variants"][0]["id"], "quantity_change": -5, "reason": "damaged"},
    )
    assert steal.status_code == 404
    stock = seller_call(client, "get", "/stock", a["token"]).json()
    assert [row["sku"] for row in stock] == ["VAS-S"] and stock[0]["on_hand"] == 5
    # Store products are not editable from the seller API either.
    assert (
        seller_call(client, "get", f"/products/{market['product']['id']}", a["token"]).status_code
        == 404
    )
    # Sellers cannot create bundles or downloads.
    bundle = seller_call(
        client,
        "post",
        "/products",
        a["token"],
        {"name": "Kit", "type": "bundle", "variants": [{"sku": "KIT", "price": "1"}]},
    )
    assert bundle.status_code == 400

    # Suspension revokes sessions and hides the seller's products.
    call(client, "post", f"/marketplace/product-approvals/{pa['id']}/approve", staff)
    assert store(client, "get", f"/catalog/products/{pa['slug']}", None).status_code == 200
    r = call(client, "post", f"/marketplace/sellers/{a['id']}/suspend", staff, {"reason": "KYC"})
    assert r.json()["status"] == "suspended"
    assert seller_call(client, "get", "/profile", a["token"]).status_code == 401
    assert store(client, "get", f"/catalog/products/{pa['slug']}", None).status_code == 404
    assert store(client, "get", "/sellers/craft-house", None).status_code == 404
    call(client, "post", f"/marketplace/sellers/{a['id']}/reactivate", staff)
    assert store(client, "get", "/sellers/craft-house", None).status_code == 200


def test_other_tenant_cannot_reach_sellers(client, market, tenant_a, tenant_b) -> None:
    a = onboard(client, market["staff"], tenant_a)
    # The seller account exists only in tenant A.
    assert (
        login(client, prefix=SP, host_name=host("bravo"), email="craft@example.com").status_code
        == 401
    )  # no such seller account in the other store
    assert seller_call(client, "get", "/profile", a["token"], slug="bravo").status_code == 401
    with tenant_context(tenant_b.tenant):
        assert Seller.objects.count() == 0


# ---------------------------------------------------------------------------
# Product approval and storefront visibility
# ---------------------------------------------------------------------------
def test_product_approval_and_visibility(client, market, tenant_a) -> None:
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    p = seller_product(client, a["token"])
    assert p["approval_status"] == "pending"
    slugs = [x["slug"] for x in store(client, "get", "/catalog/products", None).json()["results"]]
    assert p["slug"] not in slugs
    assert store(client, "get", f"/catalog/products/{p['slug']}", None).status_code == 404

    queue = call(client, "get", "/marketplace/product-approvals", staff).json()["results"]
    assert [q["id"] for q in queue] == [p["id"]]
    r = call(
        client,
        "post",
        f"/marketplace/product-approvals/{p['id']}/reject",
        staff,
        {"reason": "Blurry photos"},
    )
    assert r.status_code == 200
    mine = seller_call(client, "get", f"/products/{p['id']}", a["token"]).json()
    assert mine["approval_status"] == "rejected" and mine["rejection_reason"] == "Blurry photos"
    # Editing sends it back for review.
    again = seller_call(client, "put", f"/products/{p['id']}", a["token"], edit(p, "Blue Vase"))
    assert again.status_code == 200 and again.json()["approval_status"] == "pending"
    call(client, "post", f"/marketplace/product-approvals/{p['id']}/approve", staff)
    p = again.json()

    detail = store(client, "get", f"/catalog/products/{p['slug']}", None).json()
    assert detail["sold_by"] == {"name": "Craft House", "slug": "craft-house"}
    assert (
        store(client, "get", f"/catalog/products/{market['product']['slug']}", None).json()[
            "sold_by"
        ]
        is None
    )
    by_seller = store(client, "get", "/catalog/products?seller=craft-house", None).json()["results"]
    assert [x["slug"] for x in by_seller] == [p["slug"]]

    # Turning the marketplace off hides every seller product again.
    call(client, "patch", "/marketplace/settings", staff, {"enabled": False})
    assert store(client, "get", f"/catalog/products/{p['slug']}", None).status_code == 404
    assert seller_call(client, "get", "/profile", a["token"]).status_code == 404

    # Without approval required, seller products go live straight away.
    call(
        client,
        "patch",
        "/marketplace/settings",
        staff,
        {"enabled": True, "require_product_approval": False},
    )
    q = seller_product(client, a["token"], name="Bowl", stock=0)
    assert q["approval_status"] == "approved"
    assert store(client, "get", f"/catalog/products/{q['slug']}", None).status_code == 200


# ---------------------------------------------------------------------------
# Commission
# ---------------------------------------------------------------------------
def test_commission_precedence_and_rounding(client, market, tenant_a) -> None:
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    home = make_cat(client, staff, "Home")
    decor = make_cat(client, staff, "Decor", parent=home["id"])
    p = seller_product(client, a["token"], primary_category=decor["id"], stock=0)

    def rate():
        with tenant_context(tenant_a.tenant):
            from apps.catalog.models import Product

            return mp.commission_for(Product.objects.get(pk=p["id"]), Decimal("333.33"), 3)

    assert rate() == (Decimal("33.33"), "default (10.00%)")
    rule = call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {
            "scope": "category",
            "category": home["id"],
            "commission_type": "percentage",
            "value": "15",
        },
    )
    assert rule.status_code == 201, rule.json()
    assert rate()[0] == Decimal("50.00")
    call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {
            "scope": "category",
            "category": decor["id"],
            "commission_type": "percentage",
            "value": "12.5",
        },
    )
    assert rate()[0] == Decimal("41.67")  # deepest category wins, half-up rounding
    call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {"scope": "seller", "seller": a["id"], "commission_type": "percentage", "value": "5"},
    )
    assert rate()[0] == Decimal("16.67")
    fixed = call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {"scope": "product", "product": p["id"], "commission_type": "fixed", "value": "200"},
    )
    assert fixed.status_code == 201
    assert rate()[0] == Decimal("333.33")  # 600 per 3 units, capped at the line total
    dup = call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {"scope": "product", "product": p["id"], "commission_type": "fixed", "value": "1"},
    )
    assert dup.status_code == 409
    too_much = call(
        client,
        "post",
        "/marketplace/commission-rules",
        staff,
        {"scope": "seller", "seller": a["id"], "commission_type": "percentage", "value": "101"},
    )
    assert too_much.status_code == 400
    rules = call(client, "get", "/marketplace/commission-rules", staff).json()
    assert {r["scope"] for r in rules} == {"category", "seller", "product"}
    assert any(r["target_name"] == "Craft House" for r in rules)


# ---------------------------------------------------------------------------
# Orders: split, seller fulfilment, delivery, earnings, payouts, returns, reviews
# ---------------------------------------------------------------------------
def test_order_split_fulfilment_earnings_and_payouts(
    client, market, tenant_a, make_customer
) -> None:
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    b = onboard(
        client, staff, tenant_a, "Loom Works", "loom@example.com", gstin="", pan="PQRST1234K"
    )
    pa = seller_product(client, a["token"])
    call(client, "post", f"/marketplace/product-approvals/{pa['id']}/approve", staff)

    token = customer(client, make_customer, tenant_a)
    add(client, token, market["variant"], 1)  # store's own product, 250
    add(client, token, pa["variants"][0]["id"], 2)  # seller product, 2 x 1000
    r = checkout(client, token)
    assert r.status_code == 201, r.json()
    order = r.json()["order"]
    oid, number = order["id"], order["number"]
    store_line = next(ln["id"] for ln in order["lines"] if ln["sku"] == "MUG")

    split = call(client, "get", "/marketplace/seller-orders", staff).json()["results"]
    assert len(split) == 1
    so = split[0]
    assert so["number"] == f"{number}-V1" and so["status"] == "pending"
    assert (so["subtotal"], so["commission_total"], so["earning_total"]) == (
        "2000.00",
        "200.00",
        "1800.00",
    )
    assert [ln["sku"] for ln in so["lines"]] == ["VAS-S"]

    # Seller B sees nothing; seller A sees the order with only the delivery area before accepting.
    assert seller_call(client, "get", "/orders", b["token"]).json()["results"] == []
    assert seller_call(client, "get", f"/orders/{so['id']}", b["token"]).status_code == 404
    assert seller_call(client, "post", f"/orders/{so['id']}/accept", b["token"]).status_code == 404
    mine = seller_call(client, "get", f"/orders/{so['id']}", a["token"]).json()
    assert (
        "line1" not in mine["shipping_address"] and mine["shipping_address"]["city"] == "Bengaluru"
    )
    assert "email" not in str(mine["shipping_address"])

    assert seller_call(client, "post", f"/orders/{so['id']}/pack", a["token"]).status_code == 409
    acc = seller_call(client, "post", f"/orders/{so['id']}/accept", a["token"])
    assert acc.status_code == 200 and acc.json()["status"] == "accepted"
    assert acc.json()["shipping_address"]["line1"] == "12 MG Road"
    assert (
        seller_call(client, "post", f"/orders/{so['id']}/pack", a["token"]).json()["status"]
        == "packed"
    )
    sent = seller_call(
        client,
        "post",
        f"/orders/{so['id']}/dispatch",
        a["token"],
        {"carrier": "Delhivery", "tracking_number": "DL-998"},
    )
    assert sent.status_code == 200, sent.json()
    assert sent.json()["status"] == "dispatched"
    assert sent.json()["tracking"]["url"] == "https://www.delhivery.com/track/package/DL-998"
    label = seller_call(client, "get", f"/orders/{so['id']}/label", a["token"])
    assert label.status_code == 200 and label.content.startswith(b"%PDF")

    detail = call(client, "get", f"/orders/{oid}", staff).json()
    assert detail["status"] == "partially_fulfilled" and len(detail["shipments"]) == 1
    admin_label = call(
        client, "get", f"/orders/{oid}/shipments/{detail['shipments'][0]['id']}/label", staff
    )
    assert admin_label.status_code == 200 and admin_label["Content-Type"] == "application/pdf"

    call(client, "post", f"/orders/{oid}/shipments", staff, {"lines": {store_line: 1}})
    delivered = call(client, "post", f"/orders/{oid}/status", staff, {"status": "delivered"})
    assert delivered.status_code == 200, delivered.json()

    # Earnings are held for the return window.
    earnings = seller_call(client, "get", "/earnings", a["token"]).json()
    assert earnings["balance"]["held"] == "1800.00" and earnings["balance"]["available"] == "0.00"
    early = call(
        client,
        "post",
        "/marketplace/payouts",
        staff,
        {"seller": a["id"], "amount": "100", "reference": "UTR1"},
    )
    assert early.status_code == 409

    with tenant_context(tenant_a.tenant):
        LedgerEntry.objects.filter(kind="earning").update(
            available_at=timezone.now() - timedelta(minutes=1)
        )
    too_much = call(
        client,
        "post",
        "/marketplace/payouts",
        staff,
        {"seller": a["id"], "amount": "1800.01", "reference": "UTR1"},
    )
    assert too_much.status_code == 409
    paid = call(
        client,
        "post",
        "/marketplace/payouts",
        staff,
        {"seller": a["id"], "amount": "800", "reference": "UTR123"},
    )
    assert paid.status_code == 201 and paid.json()["seller_name"] == "Craft House"
    bal = seller_call(client, "get", "/earnings", a["token"]).json()["balance"]
    assert (bal["available"], bal["paid_out"], bal["lifetime_earnings"]) == (
        "1000.00",
        "800.00",
        "1800.00",
    )
    payouts = seller_call(client, "get", "/payouts", a["token"]).json()
    assert [p["reference"] for p in payouts] == ["UTR123"]
    assert seller_call(client, "get", "/payouts", b["token"]).json() == []
    dash = seller_call(client, "get", "/dashboard", a["token"]).json()
    assert dash["orders"] == 1 and dash["sales"] == "2000.00" and dash["earnings"] == "1800.00"

    # Customer sees the seller order and can review the seller once.
    mine = store(client, "get", f"/account/orders/{number}", token).json()
    assert mine["seller_orders"][0]["seller_slug"] == "craft-house"
    assert mine["seller_orders"][0]["can_review"] is True
    rv = store(
        client,
        "post",
        "/account/seller-reviews",
        token,
        {"seller_order": so["id"], "rating": 5, "body": "Lovely"},
    )
    assert rv.status_code == 201
    again = store(
        client, "post", "/account/seller-reviews", token, {"seller_order": so["id"], "rating": 1}
    )
    assert again.status_code == 409
    other = customer(client, make_customer, tenant_a, email="other@example.com")
    assert (
        store(
            client,
            "post",
            "/account/seller-reviews",
            other,
            {"seller_order": so["id"], "rating": 1},
        ).status_code
        == 404
    )
    public = store(client, "get", "/sellers/craft-house", None).json()
    assert public["rating"]["count"] == 1 and public["city"] == "Mysuru"
    assert (
        store(client, "get", f"/account/orders/{number}", token).json()["seller_orders"][0][
            "can_review"
        ]
        is False
    )

    # A return of one seller unit takes back that unit's earning.
    seller_line = next(ln["id"] for ln in order["lines"] if ln["sku"] == "VAS-S")
    ret = store(
        client,
        "post",
        f"/account/orders/{number}/returns",
        token,
        {"reason": "damaged", "lines": {seller_line: 1}},
    )
    assert ret.status_code == 201, ret.json()
    rid = ret.json()["returns"][0]["id"]
    call(client, "post", f"/returns/{rid}/approve", staff)
    call(client, "post", f"/returns/{rid}/receive", staff, {"restock": True})
    bal = seller_call(client, "get", "/earnings", a["token"]).json()["balance"]
    assert bal["available"] == "100.00"  # 1000 - 900 (one unit minus its commission)
    entries = seller_call(client, "get", "/earnings", a["token"]).json()["entries"]
    assert {e["kind"] for e in entries} == {"earning", "payout", "reversal"}


def test_seller_rejecting_whole_order_cancels_it(client, market, tenant_a, make_customer) -> None:
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    pa = seller_product(client, a["token"])
    call(client, "post", f"/marketplace/product-approvals/{pa['id']}/approve", staff)
    token = customer(client, make_customer, tenant_a)
    add(client, token, pa["variants"][0]["id"], 2)
    order = checkout(client, token).json()["order"]
    with tenant_context(tenant_a.tenant):
        assert mp.balance(Seller.objects.get(pk=a["id"]))["held"] == Decimal("0")
    so = seller_call(client, "get", "/orders", a["token"]).json()["results"][0]
    assert seller_call(client, "get", "/stock", a["token"]).json()[0]["on_hand"] == 3
    r = seller_call(
        client, "post", f"/orders/{so['id']}/reject", a["token"], {"reason": "Out of clay"}
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    detail = store(client, "get", f"/account/orders/{order['number']}", token).json()
    assert detail["status"] == "cancelled"
    assert seller_call(client, "get", "/stock", a["token"]).json()[0]["on_hand"] == 5  # restocked


# ---------------------------------------------------------------------------
# Logistics: shipping zones (available without the marketplace)
# ---------------------------------------------------------------------------
def test_shipping_zones_override_flat_rate(client, shop, tenant_a, make_customer) -> None:  # noqa: F811
    staff = shop["staff"]
    bad = call(
        client,
        "post",
        "/settings/shipping-zones",
        staff,
        {"name": "Bad", "pin_prefixes": ["56a"], "rate": "10"},
    )
    assert bad.status_code == 400
    z = call(
        client,
        "post",
        "/settings/shipping-zones",
        staff,
        {"name": "Bengaluru", "pin_prefixes": ["560"], "rate": "30", "free_above": "400"},
    )
    assert z.status_code == 201, z.json()
    call(
        client,
        "post",
        "/settings/shipping-zones",
        staff,
        {"name": "Karnataka", "states": ["Karnataka"], "rate": "70"},
    )
    assert len(call(client, "get", "/settings/shipping-zones", staff).json()) == 2

    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"], 1)  # 250
    order = checkout(client, token).json()["order"]
    assert order["shipping_total"] == "30.00"  # longest PIN prefix wins over the state

    add(client, token, shop["variant"], 2)  # 500 >= free_above
    order = checkout(client, token).json()["order"]
    assert order["shipping_total"] == "0.00"

    add(client, token, shop["variant"], 1)
    elsewhere = checkout(client, token, address={**ADDRESS, "postal_code": "571001"}).json()[
        "order"
    ]
    assert elsewhere["shipping_total"] == "70.00"  # state zone

    zid = z.json()["id"]
    assert call(client, "delete", f"/settings/shipping-zones/{zid}", staff).status_code == 204
    assert len(call(client, "get", "/settings/shipping-zones", staff).json()) == 1

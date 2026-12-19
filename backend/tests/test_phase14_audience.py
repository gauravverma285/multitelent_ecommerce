"""Phase 14 step 6: marketing consent ledger and segments (module ``campaigns``)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import importlib
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns import services
from apps.campaigns.models import MarketingConsent
from core.tenant_context import tenant_context

from .conftest import PASSWORD, host
from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, add, checkout, customer, shop, store  # noqa: F401
from .test_phase13_couriers import enable
from .test_phase14_loyalty import deliver

pytestmark = pytest.mark.django_db
S = "/api/v1/store"
PUNE = {
    **ADDRESS,
    "line1": "3 Lake View",
    "city": "Pune",
    "state": "Maharashtra",
    "postal_code": "411001",
}


def on(tenant, make_plan) -> None:
    enable(tenant, make_plan, modules=("campaigns",), name="campaigns")


def entries(tenant, address=None) -> list[MarketingConsent]:
    with tenant_context(tenant.tenant):
        qs = MarketingConsent.objects.all()
        if address:
            qs = qs.filter(address=address)
        return list(qs.order_by("created_at", "id"))


def newsletter(client, email, slug="alpha"):
    return client.post(
        f"{S}/newsletter",
        {"email": email},
        format="json",
        HTTP_HOST=host(slug),
        HTTP_USER_AGENT="Test browser",
    )


def test_module_gate(client, shop, tenant_a, make_plan, make_customer) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/audience", staff).status_code == 403
    token = customer(client, make_customer, tenant_a)
    prefs = store(client, "get", "/account/marketing", token).json()
    assert prefs["available"] is False and prefs["email"] is False
    assert store(client, "patch", "/account/marketing", token, {"email": True}).status_code == 404
    options = store(client, "get", "/checkout/options", token).json()
    assert options["marketing_email"] is False and options["marketing_whatsapp"] is False
    # Ticking a box the store never showed records nothing.
    add(client, token, shop["variant"])
    assert checkout(client, token, marketing_email=True).status_code == 201
    assert entries(tenant_a) == []
    # Newsletter sign-ups and unsubscribe links are always recorded (today's behaviour kept).
    assert newsletter(client, "fan@example.com").status_code == 202
    assert [e.granted for e in entries(tenant_a, "fan@example.com")] == [True]


def test_copy_of_old_records(tenant_a, make_customer) -> None:
    """The migration's SQL: newsletter subscribers become opt-ins, old opt-outs opt-outs; the
    later of the two wins for an address that has both."""
    from apps.builder.models import NewsletterSubscription

    copy = importlib.import_module("apps.campaigns.migrations.0002_copy_old_consent").COPY
    buyer = make_customer(tenant_a, "buyer@example.com")
    with tenant_context(tenant_a.tenant):
        NewsletterSubscription.objects.create(email="Fan@Example.com")
        old = NewsletterSubscription.objects.create(email="buyer@example.com")
        NewsletterSubscription.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
    with connection.cursor() as c:
        # The old table is gone after the migration; a temporary copy stands in for it.
        c.execute(
            "CREATE TEMP TABLE promotions_opt_out "
            "(tenant_id uuid, customer_id uuid, created_at timestamptz)"
        )
        c.execute(
            "INSERT INTO promotions_opt_out VALUES (%s, %s, now() - interval '1 day')",
            [str(tenant_a.tenant.pk), str(buyer.pk)],
        )
        c.execute(copy)
        c.execute("DROP TABLE promotions_opt_out")
    with tenant_context(tenant_a.tenant):
        rows = {
            (e.address, e.granted, e.source, e.customer_id) for e in MarketingConsent.objects.all()
        }
        assert rows == {
            ("fan@example.com", True, "import", None),
            ("buyer@example.com", True, "import", buyer.pk),
            ("buyer@example.com", False, "import", buyer.pk),
        }
        assert services.is_opted_in("email", "fan@example.com")
        assert not services.is_opted_in("email", "buyer@example.com")  # the opt-out is later
        assert list(services.email_opted_out_customers()) == [{"pk": buyer.pk}]


def test_consent_from_each_source_latest_wins(
    client, shop, tenant_a, make_plan, make_customer, monkeypatch
) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    token = customer(client, make_customer, tenant_a)
    options = store(client, "get", "/checkout/options", token).json()
    assert options["marketing_email"] is True and options["marketing_whatsapp"] is False

    # Checkout: unticked records nothing; ticked records an opt-in with the IP and browser.
    add(client, token, shop["variant"])
    assert checkout(client, token).status_code == 201
    assert entries(tenant_a) == []
    add(client, token, shop["variant"])
    body = {"payment_method": "cod", "address": ADDRESS, "marketing_email": True}
    r = store(client, "post", "/checkout", token, body, HTTP_USER_AGENT="Shop browser")
    assert r.status_code == 201, r.json()
    [e] = entries(tenant_a)
    assert (e.address, e.granted, e.source) == ("buyer@example.com", True, "checkout")
    assert e.ip_address == "127.0.0.1" and e.user_agent == "Shop browser"
    assert e.customer_id is not None  # linked to the signed-in customer

    # Account page: no.
    prefs = store(client, "patch", "/account/marketing", token, {"email": False}).json()
    assert prefs["available"] is True and prefs["email"] is False
    # The same choice again is not repeated.
    store(client, "patch", "/account/marketing", token, {"email": False})
    # Newsletter: yes again.
    newsletter(client, "BUYER@example.com")
    assert store(client, "get", "/account/marketing", token).json()["email"] is True
    # Unsubscribe link: no.
    from apps.promotions.services import unsubscribe_token

    with tenant_context(tenant_a.tenant):
        buyer = User.objects.get(email="buyer@example.com", principal_type="customer")
        link = unsubscribe_token(buyer)
    assert store(client, "post", "/marketing/unsubscribe", None, {"token": link}).status_code == 204
    history = [(e.granted, e.source) for e in entries(tenant_a, "buyer@example.com")]
    assert history == [
        (True, "checkout"),
        (False, "account"),
        (True, "newsletter"),
        (False, "unsubscribe"),
    ]
    assert store(client, "get", "/account/marketing", token).json()["email"] is False

    # WhatsApp offers: only when WhatsApp is set up; a STOP reply ends them.
    bad = store(client, "patch", "/account/marketing", token, {"whatsapp": True})
    assert bad.status_code == 409
    monkeypatch.setattr(services, "whatsapp_offered", lambda: True)
    bad = store(
        client, "patch", "/account/marketing", token, {"whatsapp": True, "whatsapp_number": "12"}
    )
    assert bad.status_code == 400 and "whatsapp_number" in bad.json()["fields"]
    prefs = store(
        client,
        "patch",
        "/account/marketing",
        token,
        {"whatsapp": True, "whatsapp_number": "98765 43210"},
    ).json()
    assert prefs["whatsapp"] is True and prefs["whatsapp_number"] == "+919876543210"
    from apps.whatsapp.services import _apply_inbound

    with tenant_context(tenant_a.tenant):
        assert (
            _apply_inbound({"type": "text", "from": "919876543210", "text": {"body": "stop"}}) == 1
        )
    assert store(client, "get", "/account/marketing", token).json()["whatsapp"] is False
    stop = entries(tenant_a, "919876543210")[-1]
    assert (stop.granted, stop.source, stop.customer_id) == (False, "reply", buyer.pk)

    # Admin: counts (latest per address) and the history, newest first.
    counts = call(client, "get", "/audience", staff).json()
    assert counts["email"] == {"opted_in": 0, "opted_out": 1}
    assert counts["whatsapp"] == {"opted_in": 0, "opted_out": 1}
    found = call(client, "get", "/audience/consents?q=98765", staff).json()
    assert [(e["granted"], e["source"]) for e in found] == [(False, "reply"), (True, "account")]
    assert found[0]["customer_email"] == "buyer@example.com"


def test_unsubscribed_customers_get_no_reminders_or_point_notices(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    customer(client, make_customer, tenant_a)
    with tenant_context(tenant_a.tenant):
        buyer = User.objects.get(email="buyer@example.com", principal_type="customer")
        assert list(services.email_opted_out_customers()) == []
        services.record("email", buyer.email, False, "account", customer=buyer)
        assert list(services.email_opted_out_customers()) == [{"pk": buyer.pk}]
        services.record("email", buyer.email, True, "newsletter")
        assert list(services.email_opted_out_customers()) == []


def _segments_shop(client, shop, tenant_a, make_customer):
    """asha: delivered order of 2 mugs to Bengaluru, 10 points, opted in to email.
    ravi: no orders, a saved address in Pune. meera: one cancelled order."""
    staff = shop["staff"]
    call(
        client,
        "post",
        "/inventory/stock/adjust",
        staff,
        {
            "variant": shop["variant"],
            "location": shop["location"]["id"],
            "quantity_change": 10,
            "reason": "found",
        },
    )
    asha = customer(client, make_customer, tenant_a, email="asha@example.com")
    add(client, asha, shop["variant"], 2)
    r = checkout(client, asha, marketing_email=True)
    deliver(client, staff, r.json()["order"]["id"])
    ravi = customer(client, make_customer, tenant_a, email="ravi@example.com")
    assert store(client, "post", "/account/addresses", ravi, PUNE).status_code == 201
    meera = customer(client, make_customer, tenant_a, email="meera@example.com")
    add(client, meera, shop["variant"], 1)
    oid = checkout(client, meera).json()["order"]["id"]
    assert (
        call(client, "post", f"/orders/{oid}/cancel", staff, {"reason": "test"}).status_code == 200
    )
    with tenant_context(tenant_a.tenant):
        from apps.loyalty.models import LoyaltyAccount

        LoyaltyAccount.objects.create(
            customer=User.objects.get(email="asha@example.com", principal_type="customer"),
            balance=10,
        )


def test_segment_rules_and_preview(client, shop, tenant_a, make_plan, make_customer) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    _segments_shop(client, shop, tenant_a, make_customer)
    with tenant_context(tenant_a.tenant):
        from apps.catalog.models import Category, Product, ProductCategory

        cat = Category.objects.create(name="Kitchen", slug="kitchen")
        ProductCategory.objects.create(
            product=Product.objects.get(pk=shop["product"]["id"]), category=cat
        )
        other = Category.objects.create(name="Garden", slug="garden")

    def who(*rules) -> list[str]:
        r = call(client, "post", "/audience/segments/preview", staff, {"rules": list(rules)})
        assert r.status_code == 200, r.json()
        body = r.json()
        assert body["count"] == len(body["sample"])
        return [m["email"] for m in body["sample"]]

    everyone = ["asha@example.com", "meera@example.com", "ravi@example.com"]
    assert who() == everyone
    assert who({"rule": "orders_count", "op": "gte", "value": 1}) == ["asha@example.com"]
    assert who({"rule": "orders_count", "op": "lte", "value": 0}) == [
        "meera@example.com",
        "ravi@example.com",  # a cancelled order does not count
    ]
    assert who({"rule": "total_spent", "op": "gte", "value": "550"}) == ["asha@example.com"]
    assert who({"rule": "total_spent", "op": "gte", "value": "550.01"}) == []
    assert who({"rule": "total_spent", "op": "lte", "value": "0"}) == [
        "meera@example.com",
        "ravi@example.com",
    ]
    assert who({"rule": "last_order", "op": "within", "days": 30}) == ["asha@example.com"]
    assert who({"rule": "last_order", "op": "not_within", "days": 30}) == []
    assert who({"rule": "bought", "product_ids": [shop["product"]["id"]]}) == ["asha@example.com"]
    assert who({"rule": "bought", "category_ids": [str(cat.pk)]}) == ["asha@example.com"]
    assert who({"rule": "bought", "category_ids": [str(other.pk)]}) == []
    assert who({"rule": "location", "field": "city", "values": ["bengaluru"]}) == [
        "asha@example.com"
    ]
    assert who({"rule": "location", "field": "state", "values": ["Maharashtra", "Goa"]}) == [
        "ravi@example.com"
    ]
    assert who({"rule": "points", "has": True}) == ["asha@example.com"]
    assert who({"rule": "points", "has": False}) == ["meera@example.com", "ravi@example.com"]
    assert who({"rule": "signed_up", "days": 1}) == everyone
    assert who({"rule": "consent", "channel": "email"}) == ["asha@example.com"]
    assert who({"rule": "consent", "channel": "whatsapp"}) == []
    # AND
    assert (
        who(
            {"rule": "orders_count", "op": "gte", "value": 1},
            {"rule": "location", "field": "city", "values": ["Pune"]},
        )
        == []
    )

    bad = call(
        client,
        "post",
        "/audience/segments/preview",
        staff,
        {
            "rules": [
                {"rule": "orders_count", "op": "more", "value": "x"},
                {"rule": "nope"},
                {"rule": "bought", "product_ids": ["00000000-0000-0000-0000-000000000000"]},
            ]
        },
    )
    assert bad.status_code == 400
    fields = bad.json()["fields"]
    assert {"rules.0.op", "rules.0.value", "rules.1", "rules.2.product_ids"} <= set(fields)
    too_many = call(
        client,
        "post",
        "/audience/segments/preview",
        staff,
        {"rules": [{"rule": "signed_up", "days": 1}] * 13},
    )
    assert too_many.status_code == 400


def test_segment_crud(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    r = call(
        client,
        "post",
        "/audience/segments",
        staff,
        {"name": "Buyers", "rules": [{"rule": "orders_count", "op": "gte", "value": 1}]},
    )
    assert r.status_code == 201, r.json()
    sid = r.json()["id"]
    assert r.json()["rules"] == [{"rule": "orders_count", "op": "gte", "value": "1"}]
    assert (
        call(
            client, "post", "/audience/segments", staff, {"name": "Buyers", "rules": []}
        ).status_code
        == 400
    )
    assert (
        call(client, "post", "/audience/segments", staff, {"name": "", "rules": []}).status_code
        == 400
    )
    r = call(client, "patch", f"/audience/segments/{sid}", staff, {"name": "Repeat buyers"})
    assert r.status_code == 200 and r.json()["name"] == "Repeat buyers"
    assert len(r.json()["rules"]) == 1  # untouched
    assert [s["name"] for s in call(client, "get", "/audience/segments", staff).json()] == [
        "Repeat buyers"
    ]
    assert call(client, "delete", f"/audience/segments/{sid}", staff).status_code == 204
    assert call(client, "get", f"/audience/segments/{sid}", staff).status_code == 404


def test_export_is_formula_safe_and_latest_only(client, shop, tenant_a, make_plan) -> None:
    on(tenant_a, make_plan)
    newsletter(client, "=sum@example.com")
    newsletter(client, "kept@example.com")
    newsletter(client, "gone@example.com")
    with tenant_context(tenant_a.tenant):
        services.record("email", "gone@example.com", False, "unsubscribe")
    r = call(client, "get", "/audience/export", shop["staff"])
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    lines = r.content.decode().splitlines()
    assert lines[0] == "email,first_name,last_name,opted_in_at,source"
    emails = [line.split(",")[0] for line in lines[1:]]
    assert emails == ["'=sum@example.com", "kept@example.com"]


def test_permissions_isolation_and_deletion(
    client, shop, tenant_a, tenant_b, make_plan, make_customer
) -> None:
    on(tenant_a, make_plan)
    enable(tenant_b, make_plan, modules=("campaigns",), name="campaigns-b")
    newsletter(client, "fan@example.com")
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"campaigns.audience.view": "all"})
    viewer = token_for(client, "viewer@alpha.test")
    assert call(client, "get", "/audience", viewer).status_code == 200
    assert call(client, "get", "/audience/export", viewer).status_code == 403
    assert (
        call(client, "post", "/audience/segments", viewer, {"name": "X", "rules": []}).status_code
        == 403
    )
    bravo = token_for(client, "owner@bravo.test", slug="bravo")
    assert call(client, "get", "/audience", bravo, slug="bravo").json()["email"]["opted_in"] == 0
    assert call(client, "get", "/audience/consents?q=fan", bravo, slug="bravo").json() == []

    # Deleting the account removes the customer's consent history.
    token = customer(client, make_customer, tenant_a)
    store(client, "patch", "/account/marketing", token, {"email": True})
    assert len(entries(tenant_a, "buyer@example.com")) == 1
    r = client.post(
        f"{S}/account/delete",
        {"password": PASSWORD},
        format="json",
        HTTP_HOST=host("alpha"),
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    assert r.status_code in (200, 204), r.content
    assert entries(tenant_a, "buyer@example.com") == []
    assert len(entries(tenant_a, "fan@example.com")) == 1

"""Phase 6: locations, stock ledger, operations, transfers, purchasing, batches, reservations."""

from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.catalog.models import ProductVariant
from apps.inventory import services
from apps.inventory.digest import send_all
from apps.inventory.models import Reservation, StockLevel, StockMovement
from core.tenant_context import tenant_context

from .test_phase3_rbac import make_staff, token_for
from .test_phase4_builder import owner
from .test_phase5_catalog import call, get, make_product

pytestmark = pytest.mark.django_db
INV = "/inventory"


def loc(client, token, name, slug="alpha", **extra):
    r = call(client, "post", f"{INV}/locations", token, {"name": name, **extra}, slug=slug)
    assert r.status_code == 201, r.json()
    return r.json()


def adjust(client, token, variant, location, change, reason="found", slug="alpha", **extra):
    return call(
        client,
        "post",
        f"{INV}/stock/adjust",
        token,
        {
            "variant": variant,
            "location": location,
            "quantity_change": change,
            "reason": reason,
            **extra,
        },
        slug=slug,
    )


def stock(client, token, variant, slug="alpha"):
    r = call(client, "get", f"{INV}/stock/{variant}", token, slug=slug)
    assert r.status_code == 200, r.json()
    return r.json()


def totals(detail):
    lv = detail["levels"]
    return (
        sum(x["on_hand"] for x in lv),
        sum(x["reserved"] for x in lv),
        sum(x["damaged"] for x in lv),
    )


def variant_obj(tenant, pk):
    with tenant_context(tenant):
        return ProductVariant.objects.select_related("product").get(pk=pk)


@pytest.fixture
def inv(client, tenant_a):
    token = owner(client)
    main = loc(client, token, "Main Warehouse")
    shop = loc(client, token, "City Store", type="store")
    p = make_product(
        client, token, name="Mug", status="active", variants=[{"sku": "MUG", "price": "250"}]
    )
    return {
        "token": token,
        "main": main,
        "shop": shop,
        "product": p,
        "variant": p["variants"][0]["id"],
        "tenant": tenant_a.tenant,
    }


def _reconciled(tenant) -> None:
    with tenant_context(tenant):
        assert services.reconcile() == []


# ---------------------------------------------------------------------------
# Locations & settings
# ---------------------------------------------------------------------------
def test_locations(client, inv) -> None:
    token, main, shop = inv["token"], inv["main"], inv["shop"]
    assert main["is_default"] is True and shop["is_default"] is False
    dup = call(client, "post", f"{INV}/locations", token, {"name": "Main Warehouse"})
    assert dup.status_code == 409
    off = call(client, "patch", f"{INV}/locations/{main['id']}", token, {"is_active": False})
    assert off.status_code == 409  # the default stays active
    r = call(client, "patch", f"{INV}/locations/{shop['id']}", token, {"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"]
    listed = call(client, "get", f"{INV}/locations", token).json()
    assert [x["is_default"] for x in listed] == [True, False]
    assert adjust(client, token, inv["variant"], main["id"], 5).status_code == 201
    assert call(client, "delete", f"{INV}/locations/{main['id']}", token).status_code == 409
    bad = call(client, "post", f"{INV}/locations", token, {"name": "X", "country": "IND"})
    assert bad.status_code == 400 and "country" in bad.json()["fields"]


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------
def test_adjustments_damage_and_write_off(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    assert adjust(client, token, v, main, 10).status_code == 201
    r = adjust(client, token, v, main, -3, reason="loss", note="broken in shelf")
    assert r.status_code == 201 and r.json()["on_hand_after"] == 7
    assert adjust(client, token, v, main, -8, reason="loss").status_code == 409
    assert adjust(client, token, v, main, 0).status_code == 400
    assert adjust(client, token, v, main, 2, reason="whatever").status_code == 400
    d = call(
        client,
        "post",
        f"{INV}/stock/damage",
        token,
        {"variant": v, "location": main, "quantity": 2},
    )
    assert d.status_code == 201
    assert totals(stock(client, token, v)) == (5, 0, 2)
    assert (
        call(
            client,
            "post",
            f"{INV}/stock/write-off",
            token,
            {"variant": v, "location": main, "quantity": 3},
        ).status_code
        == 409
    )
    assert (
        call(
            client,
            "post",
            f"{INV}/stock/write-off",
            token,
            {"variant": v, "location": main, "quantity": 2},
        ).status_code
        == 201
    )
    assert totals(stock(client, token, v)) == (5, 0, 0)
    kinds = [m["kind"] for m in stock(client, token, v)["movements"]]
    assert kinds == ["write_off", "damage", "adjustment", "adjustment"]
    _reconciled(inv["tenant"])


def test_untracked_variants_are_refused(client, inv) -> None:
    token = inv["token"]
    p = make_product(
        client,
        token,
        name="Gift Card",
        variants=[{"sku": "GIFT", "price": "500", "track_inventory": False}],
    )
    r = adjust(client, token, p["variants"][0]["id"], inv["main"]["id"], 5)
    assert r.status_code == 400 and "variant" in r.json()["fields"]


def test_database_guards_stock_and_ledger(client, inv) -> None:
    adjust(client, inv["token"], inv["variant"], inv["main"]["id"], 3)
    with tenant_context(inv["tenant"]):
        level = StockLevel.objects.get(variant_id=inv["variant"])
        with pytest.raises(DatabaseError), transaction.atomic():
            StockLevel.objects.filter(pk=level.pk).update(on_hand=-1)
        with pytest.raises(DatabaseError), transaction.atomic():
            StockLevel.objects.filter(pk=level.pk).update(reserved=4)  # more than on hand
        mv = StockMovement.objects.get(variant_id=inv["variant"])
        with pytest.raises(DatabaseError), transaction.atomic():
            StockMovement.objects.filter(pk=mv.pk).update(on_hand_change=100)
        with pytest.raises(DatabaseError), transaction.atomic():
            StockMovement.objects.filter(pk=mv.pk).delete()


def test_stock_count(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    adjust(client, token, v, main, 10)
    r = call(
        client,
        "post",
        f"{INV}/counts",
        token,
        {"location": main, "note": "monthly", "lines": [{"variant": v, "counted": 8}]},
    )
    assert r.status_code == 201, r.json()
    assert r.json()["lines"][0]["expected"] == 10 and r.json()["number"].startswith("SC-")
    assert totals(stock(client, token, v))[0] == 8
    services_variant = variant_obj(inv["tenant"], v)
    with tenant_context(inv["tenant"]):
        services.reserve(services_variant, 5, "ORDER-1")
    below = call(
        client,
        "post",
        f"{INV}/counts",
        token,
        {"location": main, "lines": [{"variant": v, "counted": 4}]},
    )
    assert below.status_code == 409
    _reconciled(inv["tenant"])


# ---------------------------------------------------------------------------
# Transfers
# ---------------------------------------------------------------------------
def test_transfer_lifecycle(client, inv) -> None:
    token, v, main, shop = inv["token"], inv["variant"], inv["main"]["id"], inv["shop"]["id"]
    adjust(client, token, v, main, 10)
    r = call(
        client,
        "post",
        f"{INV}/transfers",
        token,
        {"from_location": main, "to_location": shop, "lines": [{"variant": v, "quantity": 6}]},
    )
    assert r.status_code == 201, r.json()
    t = r.json()
    assert t["status"] == "draft" and t["number"].startswith("TR-")
    big = call(
        client,
        "post",
        f"{INV}/transfers",
        token,
        {"from_location": main, "to_location": shop, "lines": [{"variant": v, "quantity": 50}]},
    )
    assert (
        call(client, "post", f"{INV}/transfers/{big.json()['id']}/dispatch", token).status_code
        == 409
    )
    assert (
        call(client, "post", f"{INV}/transfers/{t['id']}/dispatch", token).json()["status"]
        == "in_transit"
    )
    line = t["lines"][0]["id"]
    part = call(
        client, "post", f"{INV}/transfers/{t['id']}/receive", token, {"quantities": {line: 4}}
    )
    assert part.status_code == 200 and part.json()["status"] == "in_transit"
    over = call(
        client, "post", f"{INV}/transfers/{t['id']}/receive", token, {"quantities": {line: 3}}
    )
    assert over.status_code == 400
    cancel = call(client, "post", f"{INV}/transfers/{t['id']}/cancel", token)
    assert cancel.json()["status"] == "cancelled"
    by_loc = {lv["location"]: lv["on_hand"] for lv in stock(client, token, v)["levels"]}
    assert by_loc == {main: 6, shop: 4}  # 2 unreceived went back to the source
    same = call(
        client,
        "post",
        f"{INV}/transfers",
        token,
        {"from_location": main, "to_location": main, "lines": [{"variant": v, "quantity": 1}]},
    )
    assert same.status_code == 400
    _reconciled(inv["tenant"])


# ---------------------------------------------------------------------------
# Suppliers, purchase orders, receiving, batches, costs
# ---------------------------------------------------------------------------
def test_purchase_order_receiving_batches_and_average_cost(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    sup = call(
        client,
        "post",
        f"{INV}/suppliers",
        token,
        {
            "name": "Clay Works",
            "email": "sales@clay.example",
            "currency": "INR",
            "lead_time_days": 7,
            "items": [{"variant": v, "supplier_sku": "CW-MUG", "unit_cost": "80"}],
        },
    )
    assert sup.status_code == 201, sup.json()
    assert sup.json()["items"][0]["supplier_sku"] == "CW-MUG"
    cfg = call(client, "patch", f"{INV}/stock/{v}/settings", token, {"track_batches": True})
    assert cfg.status_code == 200 and cfg.json()["track_batches"] is True

    po = call(
        client,
        "post",
        f"{INV}/purchase-orders",
        token,
        {
            "supplier": sup.json()["id"],
            "location": main,
            "lines": [{"variant": v, "quantity": 10, "unit_cost": "100.00"}],
        },
    ).json()
    assert po["number"].startswith("PO-") and po["status"] == "draft" and po["total"] == "1000.00"
    line = po["lines"][0]["id"]
    early = call(
        client,
        "post",
        f"{INV}/purchase-orders/{po['id']}/receive",
        token,
        {"lines": [{"line": line, "quantity": 1, "batch_number": "B1"}]},
    )
    assert early.status_code == 409  # not placed yet
    assert (
        call(client, "post", f"{INV}/purchase-orders/{po['id']}/place", token).json()["status"]
        == "ordered"
    )
    no_batch = call(
        client,
        "post",
        f"{INV}/purchase-orders/{po['id']}/receive",
        token,
        {"lines": [{"line": line, "quantity": 4}]},
    )
    assert no_batch.status_code == 400  # batch-tracked
    soon = (timezone.localdate() + timedelta(days=30)).isoformat()
    later = (timezone.localdate() + timedelta(days=300)).isoformat()
    r1 = call(
        client,
        "post",
        f"{INV}/purchase-orders/{po['id']}/receive",
        token,
        {"lines": [{"line": line, "quantity": 4, "batch_number": "LATE", "expires_on": later}]},
    )
    assert r1.status_code == 201 and r1.json()["status"] == "partially_received"
    over = call(
        client,
        "post",
        f"{INV}/purchase-orders/{po['id']}/receive",
        token,
        {"lines": [{"line": line, "quantity": 7, "batch_number": "X"}]},
    )
    assert over.status_code == 400
    r2 = call(
        client,
        "post",
        f"{INV}/purchase-orders/{po['id']}/receive",
        token,
        {"lines": [{"line": line, "quantity": 6, "batch_number": "SOON", "expires_on": soon}]},
    )
    assert r2.json()["status"] == "received" and len(r2.json()["receipts"]) == 2
    assert (
        call(client, "post", f"{INV}/purchase-orders/{po['id']}/cancel", token).status_code == 409
    )

    detail = stock(client, token, v)
    assert totals(detail)[0] == 10 and Decimal(detail["average_cost"]) == Decimal("100")
    # A second order at a different cost moves the average.
    po2 = call(
        client,
        "post",
        f"{INV}/purchase-orders",
        token,
        {
            "supplier": sup.json()["id"],
            "location": main,
            "lines": [{"variant": v, "quantity": 10, "unit_cost": "120"}],
        },
    ).json()
    call(client, "post", f"{INV}/purchase-orders/{po2['id']}/place", token)
    call(
        client,
        "post",
        f"{INV}/purchase-orders/{po2['id']}/receive",
        token,
        {"lines": [{"line": po2["lines"][0]["id"], "quantity": 10, "batch_number": "LATE"}]},
    )
    assert Decimal(stock(client, token, v)["average_cost"]) == Decimal("110")
    val = call(client, "get", f"{INV}/reports/valuation", token).json()
    assert Decimal(val["total_value"]) == Decimal("2200.00")

    # Batch tracking cannot be switched off once there is stock.
    assert (
        call(
            client, "patch", f"{INV}/stock/{v}/settings", token, {"track_batches": False}
        ).status_code
        == 409
    )

    # FEFO: a reservation takes the soonest-expiring batch first.
    variant = variant_obj(inv["tenant"], v)
    with tenant_context(inv["tenant"]):
        held = services.reserve(variant, 8, "ORDER-FEFO")
        assert [(r.batch.number, r.quantity) for r in held] == [("SOON", 6), ("LATE", 2)]
    _reconciled(inv["tenant"])


def test_expired_batches_are_not_sellable(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    call(client, "patch", f"{INV}/stock/{v}/settings", token, {"track_batches": True})
    past = (timezone.localdate() - timedelta(days=1)).isoformat()
    r = adjust(client, token, v, main, 5, batch_number="OLD", expires_on=past)
    assert r.status_code == 201, r.json()
    detail = get(client, "/products/mug").json()
    assert detail["availability"] == "out_of_stock"
    variant = variant_obj(inv["tenant"], v)
    with tenant_context(inv["tenant"]), pytest.raises(services.InventoryError):
        services.reserve(variant, 1, "ORDER-X")


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
def test_reserve_commit_release_and_expiry(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    adjust(client, token, v, main, 5)
    variant = variant_obj(inv["tenant"], v)
    with tenant_context(inv["tenant"]):
        services.reserve(variant, 3, "ORDER-A")
        with pytest.raises(services.InventoryError):
            services.reserve(variant, 3, "ORDER-B")  # only 2 left
        services.reserve(variant, 2, "ORDER-C", ttl=timedelta(seconds=1))
        assert services.commit_reservation("ORDER-A") == 1
        assert services.commit_reservation("ORDER-A") == 0  # idempotent
    assert totals(stock(client, token, v)) == (2, 2, 0)
    # The beat task releases the expired hold.
    assert services.expire_reservations(timezone.now() + timedelta(minutes=1)) == 1
    with tenant_context(inv["tenant"]):
        assert Reservation.objects.get(reference="ORDER-C").status == "expired"
        services.reserve(variant, 2, "ORDER-D")
        assert services.release_reservation("ORDER-D") == 1
    assert totals(stock(client, token, v)) == (2, 0, 0)
    assert adjust(client, token, v, main, -2, reason="loss").status_code == 201
    kinds = {
        m["kind"]
        for m in call(client, "get", f"{INV}/movements", token, {"variant": v}).json()["results"]
    }
    assert {"reserve", "sale", "release"} <= kinds
    _reconciled(inv["tenant"])


@pytest.mark.django_db(transaction=True)
def test_concurrent_reservations_never_oversell(client, make_tenant) -> None:
    """Eight checkouts race for the last 3 units: exactly 3 succeed, stock never negative."""
    created = make_tenant("race")
    token = owner(client, "race")
    main = loc(client, token, "Main", slug="race")
    p = make_product(
        client, token, slug="race", name="Rare", variants=[{"sku": "RARE", "price": "1"}]
    )
    v = p["variants"][0]["id"]
    adjust(client, token, v, main["id"], 3, slug="race")
    tenant = created.tenant
    barrier = threading.Barrier(8)
    results: list[str] = []
    lock = threading.Lock()

    def checkout(n: int) -> None:
        try:
            barrier.wait()
            with tenant_context(tenant):
                variant = ProductVariant.objects.get(pk=v)
                services.reserve(variant, 1, f"ORDER-{n}")
            outcome = "ok"
        except services.InventoryError:
            outcome = "sold_out"
        except Exception as exc:  # surfaced in the assertion message
            outcome = f"error: {type(exc).__name__}: {exc}"
        finally:
            connection.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=checkout, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok"] * 3 + ["sold_out"] * 5
    with tenant_context(tenant):
        lv = StockLevel.objects.get(variant_id=v)
        assert (lv.on_hand, lv.reserved) == (3, 3)
        assert services.reconcile() == []


# ---------------------------------------------------------------------------
# Storefront availability, reports, exports
# ---------------------------------------------------------------------------
def test_public_availability(client, inv) -> None:
    token, v, main, shop = inv["token"], inv["variant"], inv["main"]["id"], inv["shop"]["id"]
    assert get(client, "/products/mug").json()["availability"] == "out_of_stock"
    adjust(client, token, v, main, 3)
    body = get(client, "/products/mug").json()
    assert body["availability"] == "low_stock" and body["variants"][0]["available_quantity"] is None
    adjust(client, token, v, main, 20)
    card = get(client, "/products").json()["results"][0]
    assert card["availability"] == "in_stock"
    call(client, "patch", f"{INV}/settings", token, {"show_quantities": True})
    assert get(client, "/products/mug").json()["variants"][0]["available_quantity"] == 23
    # Stock at a location that does not fulfil online orders is not sellable online.
    call(client, "patch", f"{INV}/locations/{shop}", token, {"fulfils_online": False})
    adjust(client, token, v, shop, 100)
    assert get(client, "/products/mug").json()["variants"][0]["available_quantity"] == 23

    # Bundles: as many as the scarcest component allows.
    cup = make_product(
        client, token, name="Saucer", status="active", variants=[{"sku": "SAUCER", "price": "90"}]
    )
    adjust(client, token, cup["variants"][0]["id"], main, 2)
    make_product(
        client,
        token,
        name="Tea Set",
        type="bundle",
        status="active",
        bundle_items=[
            {"variant": v, "quantity": 2},
            {"variant": cup["variants"][0]["id"], "quantity": 1},
        ],
        variants=[{"sku": "SET", "price": "500", "track_inventory": False}],
    )
    tea = get(client, "/products/tea-set").json()
    assert tea["availability"] == "low_stock" and tea["available_quantity"] == 2


def test_low_stock_reports_digest_and_export(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    adjust(client, token, v, main, 4, note='=HYPERLINK("http://evil")')
    rows = call(client, "get", f"{INV}/reports/low-stock", token).json()
    assert [(r["variant"]["sku"], r["available"]) for r in rows] == [("MUG", 4)]
    call(
        client,
        "patch",
        f"{INV}/stock/{v}/settings",
        token,
        {"reorder_rules": [{"location": main, "reorder_point": 2, "reorder_quantity": 24}]},
    )
    assert call(client, "get", f"{INV}/reports/low-stock", token).json() == []  # 4 > rule's 2
    adjust(client, token, v, main, -3, reason="loss")
    rows = call(client, "get", f"{INV}/reports/low-stock", token).json()
    assert rows[0]["location_name"] == "Main Warehouse" and rows[0]["suggested_quantity"] == 24
    listed = call(client, "get", f"{INV}/stock", token, {"low": "true"}).json()
    assert [r["variant"]["sku"] for r in listed["results"]] == ["MUG"]

    mail.outbox.clear()
    assert send_all() == 1
    assert "1 item(s) low on stock" in mail.outbox[0].subject
    assert mail.outbox[0].to == ["owner@alpha.test"]

    csv_resp = call(client, "get", f"{INV}/movements/export", token)
    body = b"".join(csv_resp.streaming_content).decode()
    assert csv_resp["Content-Type"].startswith("text/csv")
    assert "'=HYPERLINK" in body and ",-3," in body  # formulas neutralised, numbers intact
    found = call(client, "get", f"{INV}/stock/lookup", token, {"code": "mug"})
    assert found.status_code == 200 and found.json()["sku"] == "MUG"


# ---------------------------------------------------------------------------
# Permissions, isolation, catalog integration
# ---------------------------------------------------------------------------
def test_permissions_and_isolation(client, inv, tenant_b) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    adjust(client, token, v, main, 5)
    make_staff(inv["tenant"], "viewer@alpha.test", grants={"inventory.stock.view": "all"})
    viewer = token_for(client, "viewer@alpha.test")
    assert call(client, "get", f"{INV}/stock", viewer).status_code == 200
    assert adjust(client, viewer, v, main, 1).status_code == 403
    assert call(client, "get", f"{INV}/reports/valuation", viewer).status_code == 403
    assert call(client, "post", f"{INV}/locations", viewer, {"name": "X"}).status_code == 403

    b = owner(client, "bravo")
    b_loc = loc(client, b, "Bravo WH", slug="bravo")
    assert call(client, "get", f"{INV}/stock/{v}", b, slug="bravo").status_code == 404
    r = adjust(client, b, v, b_loc["id"], 5, slug="bravo")
    assert r.status_code == 400 and "variant" in r.json()["fields"]
    r = adjust(client, token, v, b_loc["id"], 5)
    assert r.status_code == 400 and "location" in r.json()["fields"]
    assert call(client, "get", f"{INV}/movements", b, slug="bravo").json()["count"] == 0


def test_products_with_stock_history_cannot_be_deleted(client, inv) -> None:
    token, v, main = inv["token"], inv["variant"], inv["main"]["id"]
    adjust(client, token, v, main, 1)
    r = call(
        client,
        "post",
        "/catalog/products/bulk",
        token,
        {"ids": [inv["product"]["id"]], "action": "delete"},
    )
    assert r.status_code == 409 and r.json()["code"] == "has_stock_history"


def test_celery_tasks_run(client, inv) -> None:
    from apps.inventory.tasks import release_expired_reservations, send_low_stock_digests

    assert release_expired_reservations() == 0
    assert send_low_stock_digests() == 1  # the active product has no stock

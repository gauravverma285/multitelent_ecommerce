"""Phase 12 (5/10): stock count sheets. Plan a count, freeze the items, count blind, review the
variances (sales during the count are accounted for), recount, and apply once."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import pytest

from apps.inventory.models import StockMovement
from core.tenant_context import tenant_context

from .test_phase5_catalog import call, owner
from .test_phase8_orders import add, checkout, customer, on_hand, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
CS = "/inventory/count-sheets"


def sell(client, make_customer, tenant_a, variant, email):
    token = customer(client, make_customer, tenant_a, email=email)
    add(client, token, variant, 1)
    r = checkout(client, token, "cod")
    assert r.status_code == 201, r.json()


def new_sheet(client, shop, **extra):
    r = call(
        client,
        "post",
        CS,
        shop["staff"],
        {"location": shop["location"]["id"], "variants": [shop["variant"]], **extra},
    )
    assert r.status_code == 201, r.json()
    return r.json()


def test_frozen_blind_count_with_sales_during_the_count(
    client, shop, tenant_a, make_customer
) -> None:
    staff, loc, mug = shop["staff"], shop["location"]["id"], shop["variant"]
    sheet = new_sheet(client, shop, freeze=True, blind=True, note="Year end")
    assert sheet["status"] == "draft" and sheet["line_count"] == 1
    # A draft does not freeze anything yet.
    adj = {"variant": mug, "location": loc, "quantity_change": 1, "reason": "found"}
    assert call(client, "post", "/inventory/stock/adjust", staff, adj).status_code == 201  # 6

    started = call(client, "post", f"{CS}/{sheet['id']}/start", staff).json()
    assert started["status"] == "in_progress"
    line = started["lines"][0]
    assert line["expected"] is None and line["start_on_hand"] is None  # blind
    # Frozen: adjustments, damage, quick counts, transfers out and in are refused.
    r = call(client, "post", "/inventory/stock/adjust", staff, adj)
    assert r.status_code == 409 and r.json()["code"] == "count_in_progress"
    assert sheet["number"] in r.json()["detail"]
    dmg = {"variant": mug, "location": loc, "quantity": 1}
    assert call(client, "post", "/inventory/stock/damage", staff, dmg).status_code == 409
    quick = {"location": loc, "lines": [{"variant": mug, "counted": 1}]}
    assert call(client, "post", "/inventory/counts", staff, quick).status_code == 409
    other = call(client, "post", "/inventory/locations", staff, {"name": "Back room"}).json()
    t = call(
        client,
        "post",
        "/inventory/transfers",
        staff,
        {
            "from_location": loc,
            "to_location": other["id"],
            "lines": [{"variant": mug, "quantity": 1}],
        },
    ).json()
    d = call(client, "post", f"/inventory/transfers/{t['id']}/dispatch", staff)
    assert d.status_code == 409 and d.json()["code"] == "count_in_progress"

    # Sales go on: one sold before counting...
    sell(client, make_customer, tenant_a, mug, "before@example.com")
    assert on_hand(tenant_a, mug) == 5
    # ...the counter finds 4 (one missing)...
    c = call(
        client,
        "post",
        f"{CS}/{sheet['id']}/counts",
        staff,
        {"lines": [{"line": line["id"], "counted": 4}]},
    )
    assert c.status_code == 200, c.json()
    assert c.json()["lines"][0]["counted"] == 4 and c.json()["lines"][0]["expected"] is None
    # ...and one more sells after counting.
    sell(client, make_customer, tenant_a, mug, "after@example.com")
    assert on_hand(tenant_a, mug) == 4

    review = call(client, "post", f"{CS}/{sheet['id']}/submit", staff).json()
    assert review["status"] == "review"
    ln = review["lines"][0]
    # Expected at the moment of counting: 6 at the start, minus the sale before counting.
    assert (ln["start_on_hand"], ln["expected"], ln["counted"], ln["difference"]) == (6, 5, 4, -1)

    applied = call(client, "post", f"{CS}/{sheet['id']}/apply", staff)
    assert applied.status_code == 200, applied.json()
    assert applied.json()["status"] == "applied" and applied.json()["applied_count"]
    assert on_hand(tenant_a, mug) == 3  # the sale after counting is kept
    again = call(client, "post", f"{CS}/{sheet['id']}/apply", staff)
    assert again.status_code == 200 and on_hand(tenant_a, mug) == 3  # idempotent
    with tenant_context(tenant_a.tenant):
        moves = StockMovement.objects.filter(kind="count", reference=sheet["number"])
        assert [m.on_hand_change for m in moves] == [-1]
    # Unfrozen once applied.
    assert call(client, "post", "/inventory/stock/adjust", staff, adj).status_code == 201


def test_scan_recount_missing_lines_and_cancel(client, shop, tenant_a) -> None:
    staff, loc, mug = shop["staff"], shop["location"]["id"], shop["variant"]
    sheet = new_sheet(client, shop, freeze=True)
    sid = sheet["id"]
    # Counting needs a started sheet.
    assert call(client, "post", f"{CS}/{sid}/scan", staff, {"code": "MUG"}).status_code == 409
    started = call(client, "post", f"{CS}/{sid}/start", staff).json()
    assert started["lines"][0]["start_on_hand"] == 5  # not blind: shown
    # Two sheets cannot freeze the same items at once.
    second = new_sheet(client, shop, freeze=True)
    r = call(client, "post", f"{CS}/{second['id']}/start", staff)
    assert r.status_code == 409 and r.json()["code"] == "count_in_progress"

    r = call(client, "post", f"{CS}/{sid}/submit", staff)
    assert r.status_code == 409 and r.json()["code"] == "not_counted"
    assert call(client, "post", f"{CS}/{sid}/scan", staff, {"code": "NOPE"}).status_code == 404
    call(client, "post", f"{CS}/{sid}/scan", staff, {"code": "mug"})
    s = call(client, "post", f"{CS}/{sid}/scan", staff, {"code": "MUG", "quantity": 2}).json()
    line = s["lines"][0]
    assert line["counted"] == 3 and line["difference"] == -2
    s = call(client, "post", f"{CS}/{sid}/submit", staff).json()
    s = call(client, "post", f"{CS}/{sid}/recount", staff, {"lines": [line["id"]]}).json()
    assert s["status"] == "in_progress"
    assert s["lines"][0]["counted"] is None and s["lines"][0]["recount"] is True

    c = call(client, "post", f"{CS}/{sid}/cancel", staff).json()
    assert c["status"] == "cancelled"
    assert call(client, "post", f"{CS}/{sid}/apply", staff).status_code == 409
    adj = {"variant": mug, "location": loc, "quantity_change": 1, "reason": "found"}
    assert call(client, "post", "/inventory/stock/adjust", staff, adj).status_code == 201
    assert on_hand(tenant_a, mug) == 6


def test_whole_location_sheet_and_isolation(client, shop, tenant_a, tenant_b) -> None:
    staff, loc = shop["staff"], shop["location"]["id"]
    r = call(client, "post", CS, staff, {"location": loc})
    assert r.status_code == 201, r.json()
    assert [ln["variant"]["sku"] for ln in r.json()["lines"]] == ["MUG"]
    listed = call(client, "get", CS, staff).json()
    assert listed["count"] == 1 and listed["results"][0]["line_count"] == 1
    empty = call(client, "post", "/inventory/locations", staff, {"name": "Empty"}).json()
    assert call(client, "post", CS, staff, {"location": empty["id"]}).status_code == 400

    b_staff = owner(client, "bravo")
    sid = r.json()["id"]
    assert call(client, "get", f"{CS}/{sid}", b_staff, slug="bravo").status_code == 404
    assert call(client, "post", f"{CS}/{sid}/start", b_staff, slug="bravo").status_code == 404
    assert call(client, "get", CS, b_staff, slug="bravo").json()["count"] == 0

"""Phase 13 step 10: Razorpay go-live checklist and settlement reconciliation.

Razorpay is never called: ``http.send`` is replaced by a router that answers the settlement
recon endpoint with a response shaped like Razorpay's documented example
(tests/fixtures/razorpay_settlements). Checkout keeps using the development simulator.
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.integrations import http
from apps.payments import recon
from apps.payments.models import Payment, PaymentSettings, SettlementItem
from apps.payments.tasks import fetch_razorpay_settlements
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import S, add, checkout, customer, paid_online_order, shop, store  # noqa: F401

pytestmark = pytest.mark.django_db
FIX = Path(__file__).parent / "fixtures" / "razorpay_settlements"
KEY_ID = "rzp_live_NotARealKey01"
KEY_SECRET = "live-secret-for-tests-4471"
HOOK_SECRET = "whsec_live_tests_99"
DAY = date(2026, 11, 11)


@pytest.fixture
def razorpay(monkeypatch):
    """Answers the recon endpoint: the fixture for ``DAY``, an empty collection for other days.
    ``replies`` queues (status, body) answers; every request is recorded in ``sent``."""
    sent: list[dict] = []
    replies: list[tuple[int, bytes]] = []

    def fake_send(method, url, *, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == recon.RECON_URL, url
        query = dict(urllib.parse.parse_qsl(parts.query))
        sent.append({"method": method, "query": query, "headers": headers})
        if replies:
            return http.HttpResponse(*replies.pop(0))
        day = date(int(query["year"]), int(query["month"]), int(query["day"]))
        if day == DAY and query["skip"] == "0":
            return http.HttpResponse(200, (FIX / "recon_day.json").read_bytes())
        return http.HttpResponse(200, b'{"entity": "collection", "count": 0, "items": []}')

    monkeypatch.setattr(http, "send", fake_send)
    return SimpleNamespace(sent=sent, replies=replies)


def live_keys(client, staff, enabled=False):
    """Live keys saved. Razorpay stays off for checkout, so orders use the simulator."""
    r = call(
        client,
        "patch",
        "/settings/payments",
        staff,
        {
            "razorpay_key_id": KEY_ID,
            "razorpay_key_secret": KEY_SECRET,
            "razorpay_webhook_secret": HOOK_SECRET,
            "razorpay_enabled": enabled,
        },
    )
    assert r.status_code == 200, r.json()
    return r.json()


def as_real(tenant, number, payment_id, days_ago=5):
    """Make a simulated paid payment look like a real Razorpay one (for matching)."""
    with tenant_context(tenant.tenant):
        p = Payment.objects.get(order__number=number, status="paid")
        p.simulated = False
        p.provider_payment_id = payment_id
        p.paid_at = timezone.now() - timedelta(days=days_ago)
        p.save()


def hook(client, payload, secret=HOOK_SECRET, event_id="evt_live_1"):
    raw = json.dumps(payload).encode()
    return client.post(
        f"{S}/payments/razorpay/webhook",
        raw,
        content_type="application/json",
        HTTP_HOST=host("alpha"),
        HTTP_X_RAZORPAY_SIGNATURE=hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(),
        HTTP_X_RAZORPAY_EVENT_ID=event_id,
    )


def steps(body):
    return {s["code"]: s["done"] for s in body["checklist"]}


# ---------------------------------------------------------------------------
def test_go_live_checklist(client, shop, tenant_a, make_customer):
    staff = shop["staff"]
    body = call(client, "get", "/settings/payments", staff).json()
    assert body["key_mode"] == "" and not any(steps(body).values())
    assert body["webhook_path"] == "/api/v1/store/payments/razorpay/webhook"

    test_keys = call(
        client,
        "patch",
        "/settings/payments",
        staff,
        {"razorpay_key_id": "rzp_test_ABCDEF123", "razorpay_key_secret": "test-secret-123"},
    ).json()
    assert test_keys["key_mode"] == "test" and steps(test_keys)["live_keys"] is False
    body = live_keys(client, staff)
    assert body["key_mode"] == "live"
    assert steps(body) == {
        "live_keys": True,
        "enabled": False,
        "webhook_secret": True,
        "webhook_received": False,
        "live_payment": False,
    }

    # An online order paid through the simulator never counts as a live payment.
    token = customer(client, make_customer, tenant_a)
    add(client, token, shop["variant"])
    r = checkout(client, token, "razorpay").json()
    rzp_order = r["payment"]["order_id"]
    # A bad signature is not "a webhook received".
    entity = {"id": "pay_LIVE1", "order_id": rzp_order, "amount": 30000, "currency": "INR"}
    captured = {"event": "payment.captured", "payload": {"payment": {"entity": entity}}}
    assert hook(client, captured, secret="wrong").status_code == 400
    assert (
        steps(call(client, "get", "/settings/payments", staff).json())["webhook_received"] is False
    )
    # A real (non-simulated) payment captured by webhook with live keys ticks both.
    with tenant_context(tenant_a.tenant):
        Payment.objects.filter(provider_order_id=rzp_order).update(simulated=False)
    assert hook(client, captured).json()["result"] == "paid"
    body = call(client, "get", "/settings/payments", staff).json()
    assert steps(body)["webhook_received"] and steps(body)["live_payment"]
    assert body["last_webhook_event"] == "payment.captured" and body["live_payment_at"]


def test_fetch_matches_items_and_builds_the_report(client, shop, tenant_a, make_customer, razorpay):
    staff = shop["staff"]
    live_keys(client, staff)
    token = customer(client, make_customer, tenant_a)
    matched = paid_online_order(client, token, shop)["number"]
    as_real(tenant_a, matched, "pay_W1")
    late = paid_online_order(client, token, shop)["number"]
    as_real(tenant_a, late, "pay_LATE01", days_ago=6)
    fresh = paid_online_order(client, token, shop)["number"]
    as_real(tenant_a, fresh, "pay_FRESH1", days_ago=1)  # not late yet

    r = call(
        client,
        "post",
        "/payments/settlements/fetch",
        staff,
        {
            "start": (DAY - timedelta(days=1)).isoformat(),
            "end": (DAY + timedelta(days=1)).isoformat(),
        },
    )
    assert r.status_code == 200, r.json()
    assert r.json() == {"items": 4, "days": 3}
    # One call per day, Basic auth with the store's keys, the documented query.
    assert [s["query"]["day"] for s in razorpay.sent] == ["10", "11", "12"]
    first = razorpay.sent[0]
    assert first["query"] == {
        "year": "2026",
        "month": "11",
        "day": "10",
        "count": "1000",
        "skip": "0",
    }
    expected = base64.b64encode(f"{KEY_ID}:{KEY_SECRET}".encode()).decode()
    assert first["headers"]["Authorization"] == f"Basic {expected}"
    # Fetching again updates the same rows.
    call(
        client,
        "post",
        "/payments/settlements/fetch",
        staff,
        {"start": DAY.isoformat(), "end": DAY.isoformat()},
    )
    with tenant_context(tenant_a.tenant):
        assert SettlementItem.objects.count() == 4
        item = SettlementItem.objects.get(entity_id="pay_W1")
        assert item.payment.order.number == matched
        assert (str(item.amount), str(item.fee), str(item.tax), str(item.credit)) == (
            "300.00",
            "6.00",
            "1.08",
            "292.92",
        )

    report = call(client, "get", "/payments/settlements", staff).json()
    (s,) = report["settlements"]
    assert s == {
        "settlement_id": "setl_DGlQ1Rj8os78Ec",
        "utr": "1568176960vxp0rj",
        "settled_at": s["settled_at"],
        "items": 4,
        "gross": "1300.00",
        "refunds": "50.00",
        "fees": "35.00",
        "tax": "1.08",
        "net": "1224.04",  # 292.92 + 971.00 + 10.12 - 50.00
    }
    assert [u["order_number"] for u in report["unsettled"]] == [late]
    assert report["unsettled"][0]["days"] == 6
    assert {u["entity_id"] for u in report["unmatched"]} == {
        "pay_DEXrnipqTmWVGE",
        "rfnd_DGRcGzZSLyEdg1",
    }
    assert report["monthly_fees"] == [
        {"month": "2025-11", "items": 4, "gross": "1300.00", "fees": "35.00", "tax": "1.08"}
    ]
    assert report["last_error"] == "" and report["last_run_at"]

    # CSV export, with spreadsheet formulas neutralised.
    out = client.get(
        "/api/v1/admin/payments/settlements/export?kind=unmatched",
        HTTP_HOST=host("alpha"),
        HTTP_AUTHORIZATION=f"Bearer {staff}",
    )
    assert out.status_code == 200 and out["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(out.content.decode())))
    assert rows[0] == ["entity_id", "type", "amount", "settlement_id", "settled_at", "order_id"]
    assert len(rows) == 3
    assert recon._cell('=HYPERLINK("x")') == '\'=HYPERLINK("x")' and recon._cell("-5.00") == "-5.00"
    bad = client.get(
        "/api/v1/admin/payments/settlements/export?kind=secrets",
        HTTP_HOST=host("alpha"),
        HTTP_AUTHORIZATION=f"Bearer {staff}",
    )
    assert bad.status_code == 400

    # The late threshold is a setting.
    r = call(client, "patch", "/payments/settlements/settings", staff, {"unsettled_days": 7})
    assert r.status_code == 200
    assert call(client, "get", "/payments/settlements", staff).json()["unsettled"] == []


def test_fetch_errors_permissions_and_isolation(
    client, shop, tenant_a, tenant_b, make_customer, razorpay
):
    staff = shop["staff"]
    body = {"start": DAY.isoformat(), "end": DAY.isoformat()}
    r = call(client, "post", "/payments/settlements/fetch", staff, body)
    assert r.status_code == 409 and r.json()["code"] == "no_keys"
    live_keys(client, staff)
    too_long = {"start": "2026-09-01", "end": "2026-11-01"}
    assert call(client, "post", "/payments/settlements/fetch", staff, too_long).status_code == 400
    future = {
        "start": DAY.isoformat(),
        "end": (timezone.localdate() + timedelta(days=2)).isoformat(),
    }
    assert call(client, "post", "/payments/settlements/fetch", staff, future).status_code == 400
    razorpay.replies.append(
        (401, b'{"error": {"code": "BAD_REQUEST_ERROR", "description": "Authentication failed"}}')
    )
    r = call(client, "post", "/payments/settlements/fetch", staff, body)
    assert r.status_code == 502 and r.json()["detail"] == "Razorpay refused the API keys."
    report = call(client, "get", "/payments/settlements", staff).json()
    assert report["last_error"] == "Razorpay refused the API keys."

    make_staff(tenant_a.tenant, "books@alpha.test", grants={"payments.settlement.view": "all"})
    books = token_for(client, "books@alpha.test")
    assert call(client, "get", "/payments/settlements", books).status_code == 200
    assert call(client, "post", "/payments/settlements/fetch", books, body).status_code == 403
    make_staff(tenant_a.tenant, "clerk@alpha.test", grants={"orders.order.view": "all"})
    clerk = token_for(client, "clerk@alpha.test")
    assert call(client, "get", "/payments/settlements", clerk).status_code == 403

    assert call(client, "post", "/payments/settlements/fetch", staff, body).status_code == 200
    with tenant_context(tenant_b.tenant):
        assert not SettlementItem.objects.exists()


def test_daily_task_fetches_stores_with_keys(client, shop, tenant_a, razorpay):
    live_keys(client, shop["staff"], enabled=True)
    with tenant_context(tenant_a.tenant):
        PaymentSettings.objects.update(recon_last_run_at=None)
    assert fetch_razorpay_settlements() == 0  # three recent days, all empty here
    assert len(razorpay.sent) == 3
    today = timezone.localdate()
    assert {s["query"]["day"] for s in razorpay.sent} == {
        f"{(today - timedelta(days=n)).day:02d}" for n in (1, 2, 3)
    }
    with tenant_context(tenant_a.tenant):
        assert PaymentSettings.objects.get().recon_last_run_at is not None

"""Phase 13 step 9: automatic seller payouts through RazorpayX.

RazorpayX is never called: ``http.send`` is replaced by a router that answers with responses
shaped like Razorpay's documented examples (tests/fixtures/razorpayx).
"""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import urllib.parse
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core import mail
from django.utils import timezone

from apps.integrations import http
from apps.integrations.models import IntegrationCall
from apps.marketplace import payouts
from apps.marketplace import razorpayx as driver
from apps.marketplace.models import LedgerEntry, Payout, Seller
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import shop, store  # noqa: F401
from .test_phase9_marketplace import market, onboard, seller_call  # noqa: F401

pytestmark = pytest.mark.django_db
FIX = Path(__file__).parent / "fixtures" / "razorpayx"
KEY_ID = "rzp_test_notreal1234"
KEY_SECRET = "secret-for-tests-5521"
HOOK_SECRET = "webhook-secret-for-tests-8812"
ACCOUNT_NUMBER = "7878780080316316"


def doc(name: str) -> bytes:
    return (FIX / f"{name}.json").read_bytes()


@pytest.fixture
def rzpx(monkeypatch):
    """Answers like RazorpayX. ``replies`` queues (status, body) answers per "METHOD path";
    every request is recorded in ``sent``."""
    sent: list[dict] = []
    replies: dict[str, list[tuple[int, bytes] | Exception]] = {}
    ids: dict[str, str] = {}

    def fake_send(method, url, *, headers, body, timeout):
        parts = urllib.parse.urlsplit(url)
        assert url.startswith(driver.BASE + "/"), url
        path = parts.path.removeprefix("/v1")
        sent.append(
            {
                "method": method,
                "path": path,
                "query": dict(urllib.parse.parse_qsl(parts.query)),
                "headers": headers,
                "json": json.loads(body) if body else None,
            }
        )
        queue = replies.get(f"{method} {path}")
        if queue:
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return http.HttpResponse(*reply)
        if method == "GET" and path == "/payouts":
            return http.HttpResponse(200, doc("payouts_list"))
        if path == "/contacts":
            return http.HttpResponse(200, doc("contact"))
        if path == "/fund_accounts":
            name = (
                "fund_account_vpa"
                if json.loads(body)["account_type"] == "vpa"
                else "fund_account_bank"
            )
            return http.HttpResponse(200, doc(name))
        if method == "POST" and path == "/payouts":
            data = json.loads(doc("payout_processing"))
            # RazorpayX gives each payout its own id; a repeat with the same key gets the same.
            key = headers["X-Payout-Idempotency"]
            ids.setdefault(key, f"pout_{len(ids) + 1:014d}")
            data["id"] = ids[key]
            data["amount"] = json.loads(body)["amount"]
            data["reference_id"] = json.loads(body)["reference_id"]
            return http.HttpResponse(200, json.dumps(data).encode())
        raise AssertionError(f"unexpected call {method} {path}")

    monkeypatch.setattr(http, "send", fake_send)
    return SimpleNamespace(sent=sent, replies=replies)


def calls(rzpx, method, path):
    return [s for s in rzpx.sent if s["method"] == method and s["path"] == path]


def setup_payouts(client, staff):
    """RazorpayX account connected, tested, enabled and chosen in payout settings."""
    r = call(
        client,
        "post",
        "/integrations/accounts",
        staff,
        {
            "provider": "razorpayx",
            "label": "RazorpayX",
            "credentials": {
                "key_id": KEY_ID,
                "key_secret": KEY_SECRET,
                "webhook_secret": HOOK_SECRET,
            },
            "settings": {"account_number": ACCOUNT_NUMBER},
        },
    )
    assert r.status_code == 201, r.json()
    aid = r.json()["id"]
    tested = call(client, "post", f"/integrations/accounts/{aid}/test", staff).json()
    assert tested["last_check_ok"] is True, tested
    assert tested["last_check_message"] == "Keys accepted. Payouts are paid from account •••• 6316."
    call(client, "patch", f"/integrations/accounts/{aid}", staff, {"enabled": True})
    s = call(
        client,
        "patch",
        "/marketplace/payout-settings",
        staff,
        {"account": aid, "minimum": "500", "mode": "IMPS"},
    )
    assert s.status_code == 200 and s.json()["account_ready"] is True, s.json()
    return aid


def earn(tenant, seller_id, amount="1800"):
    with tenant_context(tenant.tenant):
        LedgerEntry.objects.create(
            seller_id=seller_id,
            kind=LedgerEntry.Kind.EARNING,
            amount=Decimal(amount),
            available_at=timezone.now() - timedelta(minutes=1),
        )


def balance(client, token):
    return seller_call(client, "get", "/earnings", token).json()["balance"]


def sign(body: bytes, secret: str = HOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def hook(client, body: bytes, signature: str | None = None, slug: str = "alpha"):
    return client.generic(
        "POST",
        "/api/v1/store/razorpayx-webhook",
        body,
        content_type="application/json",
        HTTP_HOST=host(slug),
        HTTP_X_RAZORPAY_SIGNATURE=sign(body) if signature is None else signature,
    )


def propose_and_approve(client, staff, django_capture_on_commit_callbacks):
    proposed = call(client, "post", "/marketplace/payouts/propose", staff)
    assert proposed.status_code == 201, proposed.json()
    ids = [p["id"] for p in proposed.json()]
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", "/marketplace/payouts/approve", staff, {"ids": ids})
    assert r.status_code == 200, r.json()
    return ids


# ---------------------------------------------------------------------------
def test_offered_with_the_marketplace_and_settings_are_validated(client, market, tenant_a, rzpx):
    staff = market["staff"]
    providers = {p["code"]: p for p in call(client, "get", "/integrations/providers", staff).json()}
    assert providers["razorpayx"]["kind"] == "payouts"
    # The connection test reads one payout with Basic auth and the account number.
    aid = setup_payouts(client, staff)
    check = calls(rzpx, "GET", "/payouts")[0]
    assert check["query"] == {"account_number": ACCOUNT_NUMBER, "count": "1"}
    expected = base64.b64encode(f"{KEY_ID}:{KEY_SECRET}".encode()).decode()
    assert check["headers"]["Authorization"] == f"Basic {expected}"

    bad = call(
        client,
        "patch",
        "/marketplace/payout-settings",
        staff,
        {"account": "00000000-0000-0000-0000-000000000000", "minimum": "0", "mode": "RTGS"},
    )
    assert bad.status_code == 400
    assert set(bad.json()["fields"]) == {"account", "minimum", "mode"}
    s = call(client, "get", "/marketplace/payout-settings", staff).json()
    assert s["account"] == aid and s["minimum"] == "500.00" and s["mode"] == "IMPS"
    assert s["webhook_path"] == "/api/v1/store/razorpayx-webhook"
    # Without an enabled account nothing can be proposed.
    call(client, "patch", f"/integrations/accounts/{aid}", staff, {"enabled": False})
    r = call(client, "post", "/marketplace/payouts/propose", staff)
    assert r.status_code == 409 and r.json()["code"] == "no_payout_account"


def test_seller_payout_details_bank_or_upi(
    client, market, tenant_a, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    a = onboard(client, staff, tenant_a)
    d = seller_call(client, "get", "/payout-details", a["token"]).json()
    assert d["method"] == "bank" and d["destination"] == "Bank •••• 9012 (HDFC0001234)"
    assert "123456789012" not in json.dumps(d)

    bad = seller_call(
        client, "put", "/payout-details", a["token"], {"method": "upi", "upi_id": "nope"}
    )
    assert bad.status_code == 400 and "upi_id" in bad.json()["fields"]
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        r = seller_call(
            client,
            "put",
            "/payout-details",
            a["token"],
            {"method": "upi", "upi_id": "craft.house@okhdfc"},
        )
    assert r.status_code == 200, r.json()
    assert r.json()["upi_id"] == "cr•••@okhdfc" and r.json()["destination"] == "UPI cr•••@okhdfc"
    assert any("payout details were changed" in m.subject for m in mail.outbox)

    # Changing the bank needs the account number again.
    again = seller_call(
        client,
        "put",
        "/payout-details",
        a["token"],
        {"method": "bank", "bank_account_name": "Craft House", "bank_ifsc": "ICIC0000001"},
    )
    assert again.status_code == 400 and "bank_account_number" in again.json()["fields"]
    ok = seller_call(
        client,
        "put",
        "/payout-details",
        a["token"],
        {
            "method": "bank",
            "bank_account_name": "Craft House",
            "bank_ifsc": "ICIC0000001",
            "bank_account_number": "998877665544",
        },
    )
    assert ok.status_code == 200 and ok.json()["destination"] == "Bank •••• 5544 (ICIC0000001)"


def test_propose_approve_send_and_balances(
    client, market, tenant_a, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    setup_payouts(client, staff)
    a = onboard(client, staff, tenant_a)
    b = onboard(client, staff, tenant_a, name="Small Shop", email="small@example.com")
    earn(tenant_a, a["id"], "1800")
    earn(tenant_a, b["id"], "300")  # below the minimum

    # Only staff with marketplace.payout.approve may approve.
    make_staff(
        tenant_a.tenant,
        "clerk@alpha.test",
        grants={"marketplace.payout.view": "all", "marketplace.payout.create": "all"},
    )
    clerk = token_for(client, "clerk@alpha.test")
    proposed = call(client, "post", "/marketplace/payouts/propose", clerk)
    assert proposed.status_code == 201
    assert [(p["seller_name"], p["amount"], p["status"], p["mode"]) for p in proposed.json()] == [
        ("Craft House", "1800.00", "proposed", "IMPS")
    ]
    pid = proposed.json()[0]["id"]
    assert (
        call(client, "post", "/marketplace/payouts/approve", clerk, {"ids": [pid]}).status_code
        == 403
    )
    # Proposed money is committed: not available, not paid yet.
    bal = balance(client, a["token"])
    assert (bal["available"], bal["in_payout"], bal["paid_out"]) == ("0.00", "1800.00", "0.00")
    # A second proposal skips sellers with a payout in progress.
    assert call(client, "post", "/marketplace/payouts/propose", staff).json() == []
    # Nothing goes to RazorpayX before approval.
    assert calls(rzpx, "POST", "/payouts") == []

    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", "/marketplace/payouts/approve", staff, {"ids": [pid]})
    assert r.status_code == 200 and r.json()[0]["status"] == "approved"
    contact = calls(rzpx, "POST", "/contacts")[0]["json"]
    assert contact["name"] == "Craft House Pvt Ltd" and contact["type"] == "vendor"
    assert contact["contact"] == "9812345678"
    fund = calls(rzpx, "POST", "/fund_accounts")[0]["json"]
    assert fund == {
        "contact_id": "cont_00000000000001",
        "account_type": "bank_account",
        "bank_account": {
            "name": "Craft House",
            "ifsc": "HDFC0001234",
            "account_number": "123456789012",
        },
    }
    sent = calls(rzpx, "POST", "/payouts")[0]
    with tenant_context(tenant_a.tenant):
        payout = Payout.objects.get(pk=pid)
    assert sent["headers"]["X-Payout-Idempotency"] == payout.idempotency_key
    assert sent["json"] == {
        "account_number": ACCOUNT_NUMBER,
        "fund_account_id": "fa_00000000000001",
        "amount": 180000,
        "currency": "INR",
        "mode": "IMPS",
        "purpose": "payout",
        "queue_if_low_balance": True,
        "reference_id": pid,
        "narration": "Alpha payout",
    }
    assert payout.status == "processing" and payout.provider_payout_id == "pout_00000000000001"
    # Cancelling once it is with RazorpayX is refused.
    r = call(client, "post", f"/marketplace/payouts/{pid}/cancel", staff)
    assert r.status_code == 409
    # The seller cannot change payout details while a payout is being paid.
    r = seller_call(
        client, "put", "/payout-details", a["token"], {"method": "upi", "upi_id": "x.y@okaxis"}
    )
    assert r.status_code == 409 and r.json()["code"] == "payout_in_progress"
    # The next payout to the same details reuses the fund account.
    assert len(calls(rzpx, "POST", "/fund_accounts")) == 1


def test_retry_uses_the_same_key_and_never_pays_twice(
    client, market, tenant_a, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    setup_payouts(client, staff)
    a = onboard(client, staff, tenant_a)
    earn(tenant_a, a["id"])
    proposed = call(client, "post", "/marketplace/payouts/propose", staff).json()
    pid = proposed[0]["id"]
    with tenant_context(tenant_a.tenant):
        call(client, "post", "/marketplace/payouts/approve", staff, {"ids": [pid]})  # not sent
        rzpx.replies["POST /payouts"] = [
            (503, b'{"error": {"code": "SERVER_ERROR", "description": "Down"}}'),
            http.ProviderUnreachable("Could not reach the provider: timed out"),
        ]
        with pytest.raises(payouts.RetryLater):
            payouts.send(pid, final=False)
        p = Payout.objects.get(pk=pid)
        assert p.status == "approved" and p.attempts == 1
        assert p.failure_reason.startswith("Will try again")
        # The last attempt cannot know whether RazorpayX got it: it stays approved, with a note.
        assert payouts.send(pid, final=True) == "unconfirmed"
        p.refresh_from_db()
        assert p.status == "approved" and "Retry sends it again safely" in p.failure_reason
    r = call(client, "post", f"/marketplace/payouts/{pid}/cancel", staff)
    assert r.status_code == 409 and r.json()["code"] == "already_sent"
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", f"/marketplace/payouts/{pid}/retry", staff)
    assert r.status_code == 200
    attempts = calls(rzpx, "POST", "/payouts")
    assert len(attempts) == 3
    # Same key and the same body every time: RazorpayX answers a repeat with the first result.
    assert len({a["headers"]["X-Payout-Idempotency"] for a in attempts}) == 1
    assert all(a["json"] == attempts[0]["json"] for a in attempts)
    assert len(calls(rzpx, "POST", "/fund_accounts")) == 1
    with tenant_context(tenant_a.tenant):
        p = Payout.objects.get(pk=pid)
        assert p.status == "processing" and p.attempts == 3 and p.failure_reason == ""
        # A repeated send of a payout RazorpayX has is a no-op.
        assert payouts.send(pid, final=False) == "skipped"
    assert len(calls(rzpx, "POST", "/payouts")) == 3


def test_webhooks_signature_status_and_reversal_restores_balance(
    client, market, tenant_a, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    aid = setup_payouts(client, staff)
    a = onboard(client, staff, tenant_a)
    earn(tenant_a, a["id"])
    (pid,) = propose_and_approve(client, staff, django_capture_on_commit_callbacks)

    body = doc("webhook_processed")
    bad = hook(client, body, signature="0" * 64)
    assert bad.status_code == 401
    with tenant_context(tenant_a.tenant):
        log = IntegrationCall.objects.filter(account_id=aid, direction="in").first()
        assert log.status_code == 401 and "Signature" in log.error
        assert Payout.objects.get(pk=pid).status == "processing"

    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        r = hook(client, body)
    assert r.status_code == 200 and r.json() == {"result": "applied"}
    with tenant_context(tenant_a.tenant):
        p = Payout.objects.get(pk=pid)
    assert (p.status, p.reference) == ("processed", "523223155921")
    bal = balance(client, a["token"])
    assert (bal["available"], bal["in_payout"], bal["paid_out"]) == ("0.00", "0.00", "1800.00")
    assert any("Payout of 1800.00 recorded" in m.subject for m in mail.outbox)
    # Processed is final: a later webhook does not change it (and the money is not returned).
    assert hook(client, doc("webhook_reversed")).status_code == 200
    with tenant_context(tenant_a.tenant):
        assert Payout.objects.get(pk=pid).status == "processed"
    assert balance(client, a["token"])["available"] == "0.00"

    # A second payout is reversed by the bank: the amount returns to the balance once.
    earn(tenant_a, a["id"])
    (pid2,) = propose_and_approve(client, staff, django_capture_on_commit_callbacks)
    data = json.loads(doc("webhook_reversed"))
    data["payload"]["payout"]["entity"]["id"] = "pout_00000000000002"
    body = json.dumps(data).encode()
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert hook(client, body).status_code == 200
        assert hook(client, body).status_code == 200  # a repeated delivery changes nothing
    with tenant_context(tenant_a.tenant):
        p2 = Payout.objects.get(pk=pid2)
        returned = LedgerEntry.objects.filter(payout=p2, amount__gt=0).count()
    assert p2.status == "reversed" and p2.failure_reason == "The beneficiary account is closed."
    assert returned == 1
    bal = balance(client, a["token"])
    assert (bal["available"], bal["in_payout"], bal["paid_out"]) == ("1800.00", "0.00", "1800.00")
    assert any("reversed" in m.subject for m in mail.outbox)
    # A forged amount is ignored.
    data["payload"]["payout"]["entity"]["amount"] = 1
    body = json.dumps(data).encode()
    assert hook(client, body).json() == {"result": "ignored"}


def test_refused_payouts_fail_cancel_restores_and_manual_still_works(
    client, market, tenant_a, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    aid = setup_payouts(client, staff)
    a = onboard(client, staff, tenant_a)
    earn(tenant_a, a["id"])
    # RazorpayX refuses the bank details: nothing was created, so the money comes back.
    rzpx.replies["POST /fund_accounts"] = [(400, doc("error_bad_request"))]
    (pid,) = propose_and_approve(client, staff, django_capture_on_commit_callbacks)
    with tenant_context(tenant_a.tenant):
        p = Payout.objects.get(pk=pid)
    assert p.status == "failed"
    assert p.failure_reason == (
        "RazorpayX could not add the seller's payout details: The IFSC provided is invalid "
        "(field ifsc)"
    )
    assert balance(client, a["token"])["available"] == "1800.00"
    assert calls(rzpx, "POST", "/payouts") == []

    # Rejected keys flag the account for staff.
    rzpx.replies["POST /contacts"] = [(401, doc("error_auth"))]
    (pid,) = propose_and_approve(client, staff, django_capture_on_commit_callbacks)
    acc = call(client, "get", f"/integrations/accounts/{aid}", staff).json()
    assert acc["status"] == "error" and "refused the API keys" in acc["last_check_message"]
    call(client, "post", f"/integrations/accounts/{aid}/test", staff)  # the test passes again

    # A proposal can be cancelled; the money returns.
    proposed = call(client, "post", "/marketplace/payouts/propose", staff).json()
    r = call(client, "post", f"/marketplace/payouts/{proposed[0]['id']}/cancel", staff)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert balance(client, a["token"])["available"] == "1800.00"

    # Recording a manual payout still works.
    r = call(
        client,
        "post",
        "/marketplace/payouts",
        staff,
        {"seller": a["id"], "amount": "800", "reference": "UTR123"},
    )
    assert r.status_code == 201
    assert (r.json()["method"], r.json()["status"]) == ("manual", "processed")
    bal = balance(client, a["token"])
    assert (bal["available"], bal["paid_out"]) == ("1000.00", "800.00")
    listed = call(client, "get", "/marketplace/payouts?status=failed", staff).json()["results"]
    assert len(listed) == 2 and {p["status"] for p in listed} == {"failed"}


def test_upi_payouts_and_isolation(
    client, market, tenant_a, tenant_b, rzpx, django_capture_on_commit_callbacks
):
    staff = market["staff"]
    setup_payouts(client, staff)
    a = onboard(client, staff, tenant_a)
    seller_call(
        client,
        "put",
        "/payout-details",
        a["token"],
        {"method": "upi", "upi_id": "craft.house@okhdfc"},
    )
    earn(tenant_a, a["id"])
    (pid,) = propose_and_approve(client, staff, django_capture_on_commit_callbacks)
    fund = calls(rzpx, "POST", "/fund_accounts")[0]["json"]
    assert fund["account_type"] == "vpa" and fund["vpa"] == {"address": "craft.house@okhdfc"}
    sent = calls(rzpx, "POST", "/payouts")[0]["json"]
    assert sent["mode"] == "UPI" and sent["fund_account_id"] == "fa_00000000000002"

    # Another store sees none of it, and its webhook address does not accept alpha's events.
    with tenant_context(tenant_b.tenant):
        assert not Payout.objects.exists() and not Seller.objects.exists()
    r = hook(client, doc("webhook_processed"), slug="bravo")
    assert r.status_code == 404
    with tenant_context(tenant_a.tenant):
        assert Payout.objects.get(pk=pid).status == "processing"

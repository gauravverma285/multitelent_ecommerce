"""Phase 14 step 3: gift cards (codes, issuing, email, disable, adjust, expiry, balance check)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import logging
import re
import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from apps.gift_cards import services, tasks
from apps.gift_cards.models import GiftCard, GiftCardEntry
from core.tenant_context import tenant_context

from .conftest import bearer, host, login
from .test_phase5_catalog import call
from .test_phase8_orders import shop, store  # noqa: F401
from .test_phase13_couriers import enable
from .test_phase14_loyalty import staff_user

pytestmark = pytest.mark.django_db
CODE = re.compile(
    r"\b([A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4}-[A-HJKMNP-Z2-9]{4})\b"
)


def on(tenant, make_plan, name="gift"):
    enable(tenant, make_plan, modules=("gift_cards",), name=name)


def issue(client, staff, **body):
    data = {"amount": "500", "recipient_name": "Asha", "recipient_email": "asha@example.com"}
    data.update(body)
    r = call(client, "post", "/gift-cards", staff, data)
    assert r.status_code == 201, r.json()
    return r.json()


def balance(client, code, **headers):
    return store(client, "post", "/gift-cards/balance", None, {"code": code}, **headers)


def test_module_gate_and_settings(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/gift-cards", staff).status_code == 403
    r = balance(client, "ABCD-EFGH-JKMN-PQRS")
    assert r.status_code == 404 and r.json()["code"] == "not_available"
    on(tenant_a, make_plan)
    r = call(client, "get", "/gift-cards/settings", staff)
    assert r.json() == {
        "validity_months": 12,
        "sell_online": False,
        "preset_amounts": ["500.00", "1000.00", "2000.00"],
        "allow_custom": True,
        "custom_min": "100.00",
        "custom_max": "10000.00",
    }
    r = call(client, "patch", "/gift-cards/settings", staff, {"validity_months": 6})
    assert r.status_code == 400 and "validity_months" in r.json()["fields"]
    r = call(client, "patch", "/gift-cards/settings", staff, {"validity_months": 24})
    assert r.status_code == 200 and r.json()["validity_months"] == 24


def test_codes_are_random_and_never_stored_in_clear(client, shop, tenant_a, make_plan) -> None:
    on(tenant_a, make_plan)
    staff = shop["staff"]
    issued = [issue(client, staff, recipient_email="") for _ in range(3)]
    codes = [x["code"] for x in issued]
    assert len(set(codes)) == 3
    for code in codes:
        assert CODE.fullmatch(code), code
        assert not set(code.replace("-", "")) & set("01ILO")
    with tenant_context(tenant_a.tenant):
        for x in issued:
            card = GiftCard.objects.get(pk=x["card"]["id"])
            plain = x["code"].replace("-", "")
            stored = " ".join(
                str(v) for v in GiftCard.objects.filter(pk=card.pk).values().first().values()
            )
            assert plain not in stored and x["code"] not in stored
            assert card.last4 == plain[-4:] and len(card.code_hash) == 64
            assert services.reveal(card) == plain
            # Typed in lower case with spaces it is still found.
            assert services.find(x["code"].lower().replace("-", " ")) == card
        # The same code means nothing in another store (the hash includes the store).
        assert services.code_hash("A" * 16) != services.code_hash("A" * 16, tenant_id="other")
    # The detail never shows the code again.
    detail = call(client, "get", f"/gift-cards/{issued[0]['card']['id']}", staff).json()
    assert "code" not in detail and issued[0]["code"] not in str(detail)
    assert detail["entries"][0]["kind"] == "issue" and detail["entries"][0]["amount"] == "500.00"


def test_issue_emails_the_recipient_and_validates(
    client, shop, tenant_a, make_plan, django_capture_on_commit_callbacks
) -> None:
    on(tenant_a, make_plan)
    staff = shop["staff"]
    r = call(client, "post", "/gift-cards", staff, {"amount": "0", "recipient_email": "nope"})
    assert r.status_code == 400 and set(r.json()["fields"]) == {"amount", "recipient_email"}
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        x = issue(
            client,
            staff,
            sender_name="Ravi",
            message="Happy birthday!",
            amount="1500",
        )
    assert x["card"]["balance"] == "1500.00" and x["card"]["status"] == "active"
    today = timezone.localdate()
    assert x["card"]["expires_on"] == services.add_months(today, 12).isoformat()
    assert len(mail.outbox) == 1
    m = mail.outbox[0]
    assert m.to == ["asha@example.com"] and "Ravi sent you a ₹1,500.00 gift card" in m.subject
    assert x["code"] in m.body and "Happy birthday!" in m.body
    with tenant_context(tenant_a.tenant):
        assert GiftCard.objects.get(pk=x["card"]["id"]).sent_at is not None
    # Resend.
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", f"/gift-cards/{x['card']['id']}/resend", staff)
    assert r.status_code == 202 and len(mail.outbox) == 1 and x["code"] in mail.outbox[0].body


def test_scheduled_send_and_the_buyer_is_told(
    client, shop, tenant_a, make_plan, django_capture_on_commit_callbacks
) -> None:
    on(tenant_a, make_plan)
    mail.outbox.clear()
    later = timezone.now() + timedelta(days=3)
    with django_capture_on_commit_callbacks(execute=True):
        x = issue(client, shop["staff"], send_at=later.isoformat())
    assert mail.outbox == [] and x["card"]["scheduled"] is True
    with tenant_context(tenant_a.tenant):
        GiftCard.objects.filter(pk=x["card"]["id"]).update(sender_email="ravi@example.com")
    assert tasks.send_scheduled_gift_cards() == 0  # not yet
    with tenant_context(tenant_a.tenant):
        GiftCard.objects.filter(pk=x["card"]["id"]).update(send_at=timezone.now())
    assert tasks.send_scheduled_gift_cards() == 1
    assert [m.to for m in mail.outbox] == [["asha@example.com"], ["ravi@example.com"]]
    assert (
        "has been emailed to Asha" in mail.outbox[1].body and x["code"] not in mail.outbox[1].body
    )
    assert tasks.send_scheduled_gift_cards() == 0  # once


def test_disable_adjust_and_balance_check(client, shop, tenant_a, make_plan) -> None:
    on(tenant_a, make_plan)
    staff = shop["staff"]
    x = issue(client, staff, recipient_email="")
    cid, code = x["card"]["id"], x["code"]
    r = balance(client, code.lower())
    assert r.status_code == 200, r.json()
    assert r.json()["balance"] == "500.00" and r.json()["last4"] == code[-4:]
    assert r.json()["problem"] == ""

    r = call(client, "post", f"/gift-cards/{cid}/adjust", staff, {"amount": "-600", "note": "x"})
    assert r.status_code == 400 and r.json()["fields"]["amount"] == ["The card has only ₹500.00."]
    r = call(client, "post", f"/gift-cards/{cid}/adjust", staff, {"amount": "-120.50", "note": ""})
    assert r.status_code == 400 and "note" in r.json()["fields"]
    r = call(
        client, "post", f"/gift-cards/{cid}/adjust", staff, {"amount": "-120.50", "note": "Typo"}
    )
    assert r.status_code == 200 and r.json()["balance"] == "379.50"
    assert [e["kind"] for e in r.json()["entries"]] == ["adjust", "issue"]

    r = call(client, "post", f"/gift-cards/{cid}/status", staff, {"active": False})
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    r = balance(client, code)
    assert r.json()["problem"] == "This gift card has been disabled by the store."
    with tenant_context(tenant_a.tenant), transaction.atomic():
        with pytest.raises(services.GiftCardError) as err:
            services.redeem(GiftCard.objects.get(pk=cid), Decimal("10"))
        assert err.value.code == "card_unusable"
    call(client, "post", f"/gift-cards/{cid}/status", staff, {"active": True})

    # Search by last 4 and by the full code.
    found = call(client, "get", f"/gift-cards?search={code[-4:]}", staff).json()
    assert [c["id"] for c in found["results"]] == [cid]
    found = call(client, "get", f"/gift-cards?search={code}", staff).json()
    assert [c["id"] for c in found["results"]] == [cid]
    assert found["active_count"] == 1 and found["outstanding"] == "379.50"


def test_expiry_records_the_value_left(client, shop, tenant_a, make_plan) -> None:
    on(tenant_a, make_plan)
    x = issue(client, shop["staff"], recipient_email="")
    with tenant_context(tenant_a.tenant):
        GiftCard.objects.filter(pk=x["card"]["id"]).update(
            expires_on=timezone.localdate() - timedelta(days=1)
        )
    # Already past its date: the balance check says so before the task runs.
    r = balance(client, x["code"])
    assert (r.json()["status"], r.json()["balance"]) == ("expired", "0.00")
    assert r.json()["problem"] == "This gift card has expired."
    assert tasks.expire_gift_cards() == 1
    assert tasks.expire_gift_cards() == 0
    with tenant_context(tenant_a.tenant):
        card = GiftCard.objects.get(pk=x["card"]["id"])
        assert (card.status, card.balance) == ("expired", Decimal("0.00"))
        e = card.entries.get(kind="expire")
        assert e.amount == Decimal("-500.00") and e.note == "₹500.00 left at expiry"
    r = call(
        client, "post", f"/gift-cards/{x['card']['id']}/status", shop["staff"], {"active": True}
    )
    assert r.status_code == 409


def test_balance_checks_are_rate_limited_and_failures_logged(
    client, shop, tenant_a, make_plan, caplog
) -> None:
    on(tenant_a, make_plan)
    x = issue(client, shop["staff"], recipient_email="")
    caplog.set_level(logging.WARNING, logger="apps.gift_cards.services")
    ip = {"REMOTE_ADDR": "203.0.113.7"}
    for _ in range(9):
        assert balance(client, "AAAA-BBBB-CCCC-DDDD", **ip).status_code == 404
    assert "balance check failed" in caplog.text and "203.0.113.7" in caplog.text
    assert "AAAABBBBCCCCDDDD" not in caplog.text and "AAAA-BBBB" not in caplog.text
    assert balance(client, x["code"], **ip).status_code == 200  # the 10th
    assert balance(client, x["code"], **ip).status_code == 429  # the 11th, even with the code
    assert balance(client, x["code"], REMOTE_ADDR="203.0.113.8").status_code == 200


def test_isolation_between_stores(client, shop, tenant_a, tenant_b, make_plan) -> None:
    on(tenant_a, make_plan)
    x = issue(client, shop["staff"], recipient_email="")
    on(tenant_b, make_plan, name="gift-b")
    with tenant_context(tenant_b.tenant):
        assert GiftCard.objects.count() == 0 and GiftCardEntry.objects.count() == 0
    r = balance(client, x["code"], slug="bravo")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    b_staff = login(
        client, prefix="/api/v1/admin", host_name=host("bravo"), email="owner@bravo.test"
    )
    r = client.get(
        f"/api/v1/admin/gift-cards/{x['card']['id']}",
        HTTP_HOST=host("bravo"),
        **bearer(b_staff.json()["access_token"]),
    )
    assert r.status_code == 404


@pytest.mark.django_db(transaction=True)
def test_concurrent_redemptions_cannot_overdraw(tenant_a, make_plan) -> None:
    on(tenant_a, make_plan)
    with tenant_context(tenant_a.tenant):
        card, _code = services.issue(staff_user(tenant_a), {"amount": "500"})
    results: list[str] = []
    barrier = threading.Barrier(2)

    def spend():
        try:
            with tenant_context(tenant_a.tenant), transaction.atomic():
                barrier.wait()
                services.redeem(card, Decimal("300.00"), note="Race")
                results.append("ok")
        except services.GiftCardError as exc:
            results.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=spend) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["card_balance_changed", "ok"]
    with tenant_context(tenant_a.tenant):
        card.refresh_from_db()
        assert card.balance == Decimal("200.00")
        assert sum(e.amount for e in card.entries.all()) == card.balance

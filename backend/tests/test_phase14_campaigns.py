"""Phase 14 step 7: email campaigns (blocks, gate, sending, unsubscribe, tracking, report)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import email
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core import mail, signing
from django.utils import timezone

from apps.accounts.models import User
from apps.campaigns import sending, services
from apps.campaigns.models import Campaign, CampaignOrder, CampaignRecipient
from apps.notifications import mail as store_mail
from apps.notifications.models import StoreEmailSettings
from core.tenant_context import tenant_context

from .conftest import host
from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import add, checkout, customer, shop, store  # noqa: F401
from .test_phase13_couriers import enable
from .test_store_email import fake_smtp  # noqa: F401

pytestmark = pytest.mark.django_db
S = "/api/v1/store"
TEXT = {"type": "text", "text": "Hello **friends**, our *new* range is in. [See it](/c/new)"}


def on(tenant, make_plan) -> None:
    enable(tenant, make_plan, modules=("campaigns",), name="campaigns")


def ready(tenant, address="12 MG Road\nBengaluru 560001") -> None:
    """The store's own mail server (tested) and its postal address."""
    from apps.tax.services import settings_for_tenant

    with tenant_context(tenant.tenant):
        StoreEmailSettings.objects.update_or_create(
            defaults={
                "enabled": True,
                "host": "smtp.example.com",
                "port": 587,
                "username": "shop@example.com",
                "password_enc": store_mail._encrypt("app-password"),
                "from_email": "shop@example.com",
                "from_name": "Alpha Shop",
                "last_test_ok": True,
            }
        )
        s = settings_for_tenant()
        s.address = address
        s.save()


def people(tenant, make_customer, emails, opted=True) -> list[User]:
    out = []
    for e in emails:
        u = make_customer(tenant, e)
        if opted:
            with tenant_context(tenant.tenant):
                services.record("email", e, True, "account", customer=u)
        out.append(u)
    return out


def draft(client, staff, **extra) -> dict:
    body = {
        "name": "Spring",
        "subject": "Spring is here",
        "preheader": "New range",
        "blocks": [
            {"type": "heading", "text": "Spring sale"},
            TEXT,
            {"type": "button", "label": "Shop now", "url": "/"},
        ],
        **extra,
    }
    r = call(client, "post", "/campaigns", staff, body)
    assert r.status_code == 201, r.json()
    return r.json()


def process(tenant, minutes=0) -> int:
    with tenant_context(tenant.tenant):
        return sending.process(timezone.now() + timedelta(minutes=minutes))


def sent_to(fake) -> list[str]:
    return [to[0] for _, to, _ in fake.sent]


def parts(raw: bytes) -> tuple[email.message.Message, str, str]:
    msg = email.message_from_bytes(raw)
    html = text = ""
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            html = part.get_payload(decode=True).decode()
        elif part.get_content_type() == "text/plain":
            text = part.get_payload(decode=True).decode().replace("\r\n", "\n")
    return msg, html, text


def test_gate_test_send_and_rate_limit(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/campaigns", staff).status_code == 403
    on(tenant_a, make_plan)
    s = call(client, "get", "/campaigns/settings", staff).json()
    assert s["ready"] is False and s["hourly_limit"] == 500
    assert any("email server" in p for p in s["problems"])
    assert any("postal address" in p for p in s["problems"])
    c = draft(client, staff)
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 409 and "email server" in r.json()["detail"]

    # Test sends work without the store's server (platform sender), marked as a test.
    r = call(client, "post", f"/campaigns/{c['id']}/test", staff)
    assert r.status_code == 200 and r.json()["via"] == "platform", r.json()
    sent = mail.outbox[-1]
    assert sent.subject == "[Test] Spring is here" and sent.to == ["owner@alpha.test"]
    html = sent.alternatives[0][0]
    assert "<strong>friends</strong>" in html and "<em>new</em>" in html
    assert "(the store&#x27;s postal address)" in html  # the address is still missing
    for _ in range(4):
        assert call(client, "post", f"/campaigns/{c['id']}/test", staff).status_code == 200
    assert call(client, "post", f"/campaigns/{c['id']}/test", staff).status_code == 429

    bad = call(client, "patch", "/campaigns/settings", staff, {"hourly_limit": 0})
    assert bad.status_code == 400
    assert (
        call(client, "patch", "/campaigns/settings", staff, {"hourly_limit": 100}).json()[
            "hourly_limit"
        ]
        == 100
    )


def test_blocks_are_validated_and_escaped(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)

    def preview(*blocks):
        return call(
            client,
            "post",
            "/campaigns/preview",
            staff,
            {"subject": "S", "preheader": "<b>pre</b>", "blocks": list(blocks)},
        )

    r = preview(
        {"type": "heading", "text": '<script>alert("x")</script>'},
        {"type": "text", "text": 'Hi <img src=x onerror=alert(1)> **bold** "quoted"\n\nLine'},
        {"type": "text", "text": '[a "label"](https://example.com/?a=1&b=2)'},
        {"type": "button", "label": "<i>Go</i>", "url": 'https://example.com/x?y="1"'},
    )
    # The button URL has a quote: refused.
    assert r.status_code == 400 and "blocks.3.url" in r.json()["fields"]
    r = preview(
        {"type": "heading", "text": '<script>alert("x")</script>'},
        {"type": "text", "text": 'Hi <img src=x onerror=alert(1)> **bold** "quoted"\n\nLine'},
        {"type": "text", "text": '[a "label"](https://example.com/?a=1&b=2)'},
        {"type": "button", "label": "<i>Go</i>", "url": "https://example.com/x"},
    )
    assert r.status_code == 200, r.json()
    html, text = r.json()["html"], r.json()["text"]
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<img src=x" not in html and "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "<strong>bold</strong>" in html and "&quot;quoted&quot;" in html
    assert (
        '<a href="https://example.com/?a=1&amp;b=2"' in html and "a &quot;label&quot;</a>" in html
    )
    assert "&lt;i&gt;Go&lt;/i&gt;" in html and "&lt;b&gt;pre&lt;/b&gt;" in html
    assert (
        'a "label" (https://example.com/?a=1&b=2)' in text
        and "<i>Go</i>: https://example.com/x" in text
    )

    bad = preview(
        {"type": "text", "text": "[x](javascript:alert(1))"},
        {"type": "button", "label": "Go", "url": "javascript:alert(1)"},
        {"type": "image", "media_id": "00000000-0000-0000-0000-000000000000"},
        {"type": "products", "product_ids": []},
        {"type": "coupon", "code": "NOPE"},
        {"type": "video"},
        {"type": "heading", "text": ""},
    )
    assert bad.status_code == 400
    assert {
        "blocks.0.text",
        "blocks.1.url",
        "blocks.2.media_id",
        "blocks.3.product_ids",
        "blocks.4.code",
        "blocks.5",
        "blocks.6.text",
    } <= set(bad.json()["fields"])
    assert preview(*([{"type": "heading", "text": "x"}] * 31)).status_code == 400

    # Products and a coupon render with prices, links and the code.
    call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"code": "SPRING10", "kind": "percentage", "value": "10", "name": "Spring"},
    )
    r = preview(
        {"type": "products", "product_ids": [shop["product"]["id"]]},
        {"type": "coupon", "code": "spring10", "text": "10% off with"},
    )
    assert r.status_code == 200, r.json()
    assert "Mug" in r.json()["html"] and "₹250.00" in r.json()["html"]
    assert "http://alpha.localhost/p/" in r.json()["html"] and "SPRING10" in r.json()["html"]


def test_only_opted_in_customers_one_email_each_hourly_limit_and_unsubscribe(
    client, shop, tenant_a, make_plan, make_customer, fake_smtp, django_capture_on_commit_callbacks
) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    ready(tenant_a)
    people(tenant_a, make_customer, ["a@example.com", "b@example.com", "c@example.com"])
    people(tenant_a, make_customer, ["never@example.com"], opted=False)
    [gone] = people(tenant_a, make_customer, ["gone@example.com"])
    with tenant_context(tenant_a.tenant):
        services.record("email", "gone@example.com", False, "unsubscribe", customer=gone)
    call(client, "patch", "/campaigns/settings", staff, {"hourly_limit": 1})
    c = draft(client, staff)
    assert call(client, "get", f"/campaigns/{c['id']}", staff).json()["reachable"] == 3
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 200 and r.json()["status"] == "scheduled", r.json()
    assert (
        call(client, "patch", f"/campaigns/{c['id']}", staff, {"subject": "x"}).status_code == 409
    )

    assert process(tenant_a) == 1  # the hourly limit
    first = sent_to(fake_smtp)
    assert len(first) == 1
    detail = call(client, "get", f"/campaigns/{c['id']}", staff).json()
    assert detail["status"] == "sending" and detail["report"]["total"] == 3
    assert detail["report"]["queued"] == 2
    assert process(tenant_a) == 0  # still within the hour

    # The first email: headers, footer, and the unsubscribe link.
    msg, html, text = parts(fake_smtp.sent[0][2])
    assert msg["Subject"] == "Spring is here" and "Alpha Shop" in msg["From"]
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    one_click = re.search(r"<(.+)>", msg["List-Unsubscribe"]).group(1)
    assert one_click.startswith("http://alpha.localhost/api/v1/store/marketing/one-click?token=")
    assert "12 MG Road<br>Bengaluru 560001" in html and "12 MG Road\nBengaluru 560001" in text
    assert "/api/v1/store/campaigns/open?t=" in html
    assert "http://alpha.localhost/unsubscribe?token=" in html

    # Someone still waiting unsubscribes (one-click, as a mail app does): they are skipped.
    waiting = next(e for e in ["a@example.com", "b@example.com", "c@example.com"] if e not in first)
    with tenant_context(tenant_a.tenant):
        r = CampaignRecipient.objects.get(email=waiting)
        token = sending.unsubscribe_token(r)
    resp = client.post(
        f"{S}/marketing/one-click?token={token}",
        "List-Unsubscribe=One-Click",
        content_type="application/x-www-form-urlencoded",
        HTTP_HOST=host("alpha"),
    )
    assert resp.status_code == 200
    assert (
        client.post(f"{S}/marketing/one-click?token=bad", HTTP_HOST=host("alpha")).status_code
        == 400
    )

    assert process(tenant_a, minutes=61) == 1
    assert process(tenant_a, minutes=122) == 0  # nothing left: finished
    everyone = sent_to(fake_smtp)
    assert sorted(everyone) == sorted(
        {"a@example.com", "b@example.com", "c@example.com"} - {waiting}
    )
    assert len(everyone) == len(set(everyone))  # one email each
    report = call(client, "get", f"/campaigns/{c['id']}", staff).json()
    assert report["status"] == "sent"
    assert (
        report["report"]["sent"],
        report["report"]["skipped"],
        report["report"]["unsubscribed"],
    ) == (2, 1, 1)
    with tenant_context(tenant_a.tenant):
        assert not services.is_opted_in("email", waiting)
    listing = call(client, "get", "/campaigns", staff).json()
    assert listing[0]["sent"] == 2


def test_tracking_tokens_and_attribution(
    client, shop, tenant_a, tenant_b, make_plan, make_customer, fake_smtp
) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    ready(tenant_a)
    make_customer_ = customer(client, make_customer, tenant_a)  # buyer@example.com
    with tenant_context(tenant_a.tenant):
        buyer = User.objects.get(email="buyer@example.com", principal_type="customer")
        services.record("email", buyer.email, True, "account", customer=buyer)
    c = draft(client, staff)
    call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert process(tenant_a) == 1
    _, html, _ = parts(fake_smtp.sent[0][2])
    open_url = re.search(
        r'src="(http://alpha.localhost/api/v1/store/campaigns/open\?t=[^"]+)"', html
    ).group(1)
    clicks = re.findall(
        r'href="(http://alpha.localhost/api/v1/store/campaigns/click\?t=[^"]+)"', html
    )
    assert len(clicks) == 3  # the store name, the text link and the button

    # A forged open does nothing; a real one records the open.
    path = urlsplit(open_url)
    assert (
        client.get(f"{path.path}?t=forged", HTTP_HOST=host("alpha"))["Content-Type"] == "image/gif"
    )
    with tenant_context(tenant_a.tenant):
        assert CampaignRecipient.objects.get().opened_at is None
    assert client.get(f"{path.path}?{path.query}", HTTP_HOST=host("alpha")).status_code == 200
    with tenant_context(tenant_a.tenant):
        assert CampaignRecipient.objects.get().opened_at is not None

    # The click goes where the signed token says; a changed target or token goes home.
    link = urlsplit(clicks[1].replace("&amp;", "&"))
    r = client.get(f"{link.path}?{link.query}", HTTP_HOST=host("alpha"))
    assert r.status_code == 302 and r["Location"] == "http://alpha.localhost/c/new"
    token = parse_qs(link.query)["t"][0]
    data = signing.loads(token, salt=sending.CLICK_SALT)
    forged = signing.dumps({**data, "u": "https://evil.example"}, salt="wrong", compress=True)
    r = client.get(f"{link.path}?t={forged}", HTTP_HOST=host("alpha"))
    assert r.status_code == 302 and r["Location"] == "/"
    r = client.get(f"{link.path}?t={token}&u=https://evil.example", HTTP_HOST=host("alpha"))
    assert r["Location"] == "http://alpha.localhost/c/new"
    # Another store cannot use this store's token.
    enable(tenant_b, make_plan, modules=("campaigns",), name="campaigns-b")
    r = client.get(f"{link.path}?t={token}", HTTP_HOST=host("bravo"))
    assert r["Location"] == "/"

    # An order within 7 days of the click is credited.
    add(client, make_customer_, shop["variant"], 2)
    assert checkout(client, make_customer_).status_code == 201
    with tenant_context(tenant_a.tenant):
        assert CampaignOrder.objects.filter(campaign_id=c["id"]).count() == 1
    report = call(client, "get", f"/campaigns/{c['id']}", staff).json()["report"]
    assert report["opened"] == 1 and report["clicked"] == 1
    assert report["orders"] == 1 and report["revenue"] == "550.00"


def test_pause_resume_cancel_and_server_failures(
    client, shop, tenant_a, make_plan, make_customer, fake_smtp
) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    ready(tenant_a)
    people(tenant_a, make_customer, [f"p{i}@example.com" for i in range(3)])
    call(client, "patch", "/campaigns/settings", staff, {"hourly_limit": 1})
    c = draft(client, staff)
    cid = c["id"]
    call(client, "post", f"/campaigns/{cid}/schedule", staff, {})
    assert process(tenant_a) == 1
    assert call(client, "post", f"/campaigns/{cid}/pause", staff).json()["status"] == "paused"
    assert process(tenant_a, minutes=61) == 0  # paused: nothing goes
    assert call(client, "post", f"/campaigns/{cid}/pause", staff).status_code == 409
    assert call(client, "post", f"/campaigns/{cid}/resume", staff).json()["status"] == "sending"

    # The server refuses the login five times: retried each run, then paused with the error.
    fake_smtp.fail_login = True
    for i in range(5):
        assert process(tenant_a, minutes=61 + i) == 0
    detail = call(client, "get", f"/campaigns/{cid}", staff).json()
    assert detail["status"] == "paused" and "Paused after 5 failed tries" in detail["last_error"]
    fake_smtp.fail_login = False
    call(client, "post", f"/campaigns/{cid}/resume", staff)
    assert process(tenant_a, minutes=70) == 1

    r = call(client, "post", f"/campaigns/{cid}/cancel", staff)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    report = r.json()["report"]
    assert (report["sent"], report["skipped"], report["queued"]) == (2, 1, 0)
    assert process(tenant_a, minutes=200) == 0

    # Scheduled for later: not started early; unschedule returns it to a draft.
    later = draft(client, staff, name="Later")
    when = (timezone.now() + timedelta(days=2)).isoformat()
    assert (
        call(
            client, "post", f"/campaigns/{later['id']}/schedule", staff, {"send_at": when}
        ).status_code
        == 200
    )
    assert process(tenant_a, minutes=300) == 0
    assert (
        call(client, "post", f"/campaigns/{later['id']}/unschedule", staff).json()["status"]
        == "draft"
    )
    assert call(client, "delete", f"/campaigns/{later['id']}", staff).status_code == 204
    assert call(client, "delete", f"/campaigns/{cid}", staff).status_code == 409


def test_segment_permissions_and_isolation(
    client, shop, tenant_a, tenant_b, make_plan, make_customer, fake_smtp
) -> None:
    staff = shop["staff"]
    on(tenant_a, make_plan)
    ready(tenant_a)
    people(tenant_a, make_customer, ["x@example.com", "y@example.com"])
    seg = call(
        client,
        "post",
        "/audience/segments",
        staff,
        {
            "name": "Signed up today",
            "rules": [{"rule": "location", "field": "city", "values": ["Nowhere"]}],
        },
    ).json()
    c = draft(client, staff, segment=seg["id"])
    assert c["segment_name"] == "Signed up today" and c["reachable"] == 0
    call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert process(tenant_a) == 0
    assert call(client, "get", f"/campaigns/{c['id']}", staff).json()["status"] == "sent"
    # A segment in use cannot be deleted.
    r = call(client, "delete", f"/audience/segments/{seg['id']}", staff)
    assert r.status_code == 409 and "campaign" in r.json()["detail"]

    make_staff(
        tenant_a.tenant,
        "writer@alpha.test",
        grants={
            "campaigns.campaign.view": "all",
            "campaigns.campaign.edit": "all",
        },
    )
    writer = token_for(client, "writer@alpha.test")
    d = draft(client, writer, name="By writer")
    assert call(client, "post", f"/campaigns/{d['id']}/schedule", writer, {}).status_code == 403
    assert (
        call(client, "patch", "/campaigns/settings", writer, {"hourly_limit": 5}).status_code == 403
    )

    enable(tenant_b, make_plan, modules=("campaigns",), name="campaigns-b")
    bravo = token_for(client, "owner@bravo.test", slug="bravo")
    assert call(client, "get", "/campaigns", bravo, slug="bravo").json() == []
    assert call(client, "get", f"/campaigns/{d['id']}", bravo, slug="bravo").status_code == 404
    with tenant_context(tenant_a.tenant):
        assert Campaign.objects.count() == 2

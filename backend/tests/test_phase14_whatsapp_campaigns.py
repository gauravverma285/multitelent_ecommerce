"""Phase 14 step 8: WhatsApp campaigns (marketing templates, consent, Meta's limits, receipts).

No call reaches Meta: the Graph API is the ``meta`` fixture from the Phase 13 tests, answering
with documented responses (tests/fixtures/whatsapp)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.campaigns import sending, services
from apps.campaigns.models import CampaignRecipient, MarketingConsent
from apps.whatsapp.models import WhatsAppMessage
from apps.whatsapp.services import set_consent
from core.tenant_context import tenant_context

from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import shop  # noqa: F401
from .test_phase13_couriers import enable
from .test_phase13_whatsapp import (  # noqa: F401
    FAILED_WAMID,
    PHONE_ID,
    WABA,
    WAMID,
    doc,
    hook,
    meta,
    setup_whatsapp,
)

pytestmark = pytest.mark.django_db
SEND = f"{PHONE_ID}/messages"
TEMPLATES = f"{WABA}/message_templates"
WINTER = {
    "template": "winter_offer",
    "language": "en",
    "params": ["customer_name", "store_name", "coupon_code"],
}


@pytest.fixture
def by_number(meta, monkeypatch):
    """Answers sends per recipient: ``answers["919876543210"] = [(status, body), ...]`` ("*" for
    anyone). Numbers without answers get the documented success (with ``meta.ids``)."""
    from apps.integrations import http

    answers: dict[str, list[tuple[int, bytes]]] = {}
    inner = http.send

    def fake(method, url, *, headers, body, timeout):
        if url.endswith(f"/{SEND}") and body:
            to = json.loads(body)["to"].lstrip("+")
            queue = answers.get(to) or answers.get("*")
            if queue:
                status, payload = queue.pop(0)
                meta.sent.append(
                    {
                        "method": method,
                        "path": SEND,
                        "query": {},
                        "headers": headers,
                        "json": json.loads(body),
                    }
                )
                return http.HttpResponse(status, payload)
        return inner(method, url, headers=headers, body=body, timeout=timeout)

    monkeypatch.setattr(http, "send", fake)
    return answers


def ok(wamid: str) -> tuple[int, bytes]:
    return 200, json.dumps({"messaging_product": "whatsapp", "messages": [{"id": wamid}]}).encode()


def marketing(meta, times: int = 1) -> None:
    """The next template lists come from the fixture with marketing templates."""
    meta.replies.setdefault(TEMPLATES, []).extend([(200, doc("templates_marketing"))] * times)


def ready(client, staff, tenant, make_plan) -> None:
    setup_whatsapp(client, staff, tenant, make_plan)
    enable(tenant, make_plan, modules=("whatsapp", "campaigns"), name="wa-campaigns")
    call(
        client,
        "post",
        "/marketing/coupons",
        staff,
        {"code": "WINTER20", "kind": "percentage", "value": "20", "name": "Winter"},
    )


def person(tenant, make_customer, email, phone, first="", offers=True):
    u = make_customer(tenant, email)
    with tenant_context(tenant.tenant):
        if first:
            u.first_name = first
            u.save(update_fields=["first_name"])
        if offers:
            services.record("whatsapp", phone, True, "account", customer=u)
    return u


def draft(client, staff, **extra) -> dict:
    r = call(
        client,
        "post",
        "/campaigns",
        staff,
        {"name": "Winter", "channel": "whatsapp", **WINTER, "coupon_code": "winter20", **extra},
    )
    assert r.status_code == 201, r.json()
    return r.json()


def process(tenant, minutes=0) -> int:
    with tenant_context(tenant.tenant):
        return sending.process(timezone.now() + timedelta(minutes=minutes))


def sends(meta) -> list[dict]:
    return [s["json"] for s in meta.sent if s["path"] == SEND]


def recipients(tenant) -> dict[str, CampaignRecipient]:
    with tenant_context(tenant.tenant):
        return {r.phone: r for r in CampaignRecipient.objects.select_related("message")}


def test_gate_templates_and_checks_before_sending(client, shop, tenant_a, make_plan, meta) -> None:
    staff = shop["staff"]
    enable(tenant_a, make_plan, modules=("campaigns",), name="campaigns")
    s = call(client, "get", "/campaigns/settings", staff).json()
    assert s["whatsapp_ready"] is False and s["whatsapp_hourly_limit"] == 250
    assert "Turn on the WhatsApp module" in s["whatsapp_problems"][0]
    c = draft(client, staff, coupon_code="")
    assert c["channel"] == "whatsapp" and c["reachable"] == 0
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 409 and "WhatsApp module" in r.json()["detail"]
    assert call(client, "post", f"/campaigns/{c['id']}/test", staff).status_code == 400

    ready(client, staff, tenant_a, make_plan)
    assert call(client, "get", "/campaigns/settings", staff).json()["whatsapp_ready"] is True
    # Only templates Meta approved in the MARKETING category are offered.
    marketing(meta)
    t = call(client, "get", "/campaigns/whatsapp-templates", staff).json()
    assert [(x["name"], x["language"], x["params"]) for x in t["templates"]] == [
        ("winter_offer", "en", 3)
    ]
    assert "{{3}} at checkout" in t["templates"][0]["body"]
    assert [p["code"] for p in t["param_choices"]] == [
        "customer_name",
        "store_name",
        "coupon_code",
        "store_link",
    ]

    bad = call(
        client,
        "patch",
        f"/campaigns/{c['id']}",
        staff,
        {"params": ["password"], "coupon_code": "NOPE", "template": "Winter Offer"},
    )
    assert bad.status_code == 400
    assert {"params", "coupon_code", "template"} <= set(bad.json()["fields"])
    # The template uses a coupon code, and none is set.
    marketing(meta)
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 400 and "coupon_code" in r.json()["fields"]
    # Two values for three placeholders.
    call(
        client,
        "patch",
        f"/campaigns/{c['id']}",
        staff,
        {"params": ["customer_name", "coupon_code"], "coupon_code": "winter20"},
    )
    marketing(meta)
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 400 and "3 placeholder" in r.json()["fields"]["params"][0]
    # A template that is not approved (any more).
    call(client, "patch", f"/campaigns/{c['id']}", staff, {"template": "spring_sale", "params": []})
    marketing(meta)
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert (
        r.status_code == 400
        and "not an approved marketing template" in r.json()["fields"]["template"][0]
    )
    call(client, "patch", f"/campaigns/{c['id']}", staff, WINTER)
    marketing(meta)
    r = call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    assert r.status_code == 200 and r.json()["status"] == "scheduled", r.json()


def test_only_marketing_opt_ins_values_and_metas_answers(
    client, shop, tenant_a, make_plan, make_customer, meta, by_number
) -> None:
    staff = shop["staff"]
    ready(client, staff, tenant_a, make_plan)
    person(tenant_a, make_customer, "asha@example.com", "+91 98765 43210", first="Asha")
    person(tenant_a, make_customer, "ravi@example.com", "9876543211")
    person(tenant_a, make_customer, "meena@example.com", "9876543212")
    person(tenant_a, make_customer, "kabir@example.com", "9876543213")
    # Order updates only: not an offer opt-in.
    updates = person(tenant_a, make_customer, "updates@example.com", "9876543214", offers=False)
    with tenant_context(tenant_a.tenant):
        set_consent("9876543214", True, "checkout", customer=updates)
    # Said yes, then no.
    no = person(tenant_a, make_customer, "no@example.com", "9876543215")
    with tenant_context(tenant_a.tenant):
        services.record("whatsapp", "9876543215", False, "account", customer=no)

    c = draft(client, staff)
    assert c["reachable"] == 4
    marketing(meta)
    assert call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {}).status_code == 200
    # Asha accepted; Ravi stopped marketing messages in WhatsApp (131050); Meena hits Meta's
    # per-person limit (131049); Kabir's send is rate limited (130429, the whole account).
    by_number["919876543210"] = [ok(WAMID)]
    by_number["919876543211"] = [(400, doc("error_marketing_opt_out"))]
    by_number["919876543212"] = [(400, doc("error_marketing_limit"))]
    by_number["919876543213"] = [(400, doc("error_rate_limit"))]
    sent_now = 0
    for _ in range(4):  # an account-wide limit ends the run; the others go in the next runs
        sent_now += process(tenant_a)
    assert sent_now == 1
    first = next(s for s in sends(meta) if s["to"] == "+919876543210")
    assert first["to"] == "+919876543210"
    assert first["template"]["name"] == "winter_offer" and first["template"]["language"] == {
        "code": "en"
    }
    values = [p["text"] for p in first["template"]["components"][0]["parameters"]]
    assert values == ["Asha", "Alpha", "WINTER20"]
    assert {s["to"] for s in sends(meta)} == {
        "+919876543210",
        "+919876543211",
        "+919876543212",
        "+919876543213",
    }

    rs = recipients(tenant_a)
    assert set(rs) == {"919876543210", "919876543211", "919876543212", "919876543213"}
    assert rs["919876543210"].status == "sent" and rs["919876543210"].message.status == "accepted"
    assert rs["919876543210"].message.provider_message_id == WAMID
    assert (
        rs["919876543211"].status == "failed"
        and "stopped this store's marketing" in rs["919876543211"].error
    )
    assert (
        rs["919876543212"].status == "failed"
        and rs["919876543212"].error == "Not delivered (Meta limit)"
    )
    kabir = rs["919876543213"]
    assert kabir.status == "queued" and kabir.attempts == 1 and kabir.next_try_at is not None
    with tenant_context(tenant_a.tenant):
        # 131050 is recorded as a "no" for WhatsApp offers, from WhatsApp itself.
        assert not services.is_opted_in("whatsapp", "9876543211")
        assert (
            services.latest("whatsapp", "919876543211").source == MarketingConsent.Source.WHATSAPP
        )
        assert services.is_opted_in("whatsapp", "9876543212")  # the Meta limit is not a "no"

    # Not tried again before its time; then sent.
    assert process(tenant_a, minutes=0) == 0
    assert len(sends(meta)) == 4
    assert process(tenant_a, minutes=2) == 1
    assert recipients(tenant_a)["919876543213"].status == "sent"
    assert process(tenant_a, minutes=3) == 0
    d = call(client, "get", f"/campaigns/{c['id']}", staff).json()
    assert d["status"] == "sent"
    r = d["report"]
    assert (r["total"], r["sent"], r["failed"], r["meta_limited"], r["queued"]) == (4, 2, 2, 1, 0)
    assert {x["reason"] for x in r["failure_reasons"]} == {
        "Not delivered (Meta limit)",
        "They stopped this store's marketing messages in WhatsApp",
    }
    # The Phase 13 message log shows campaign messages too.
    log = call(client, "get", "/integrations/whatsapp/messages", staff).json()
    rows = log["results"] if isinstance(log, dict) else log
    assert any(m["event_label"] == "Campaign" for m in rows)


def test_receipts_stop_retries_and_rejected_token(
    client, shop, tenant_a, make_plan, make_customer, meta, by_number
) -> None:
    staff = shop["staff"]
    ready(client, staff, tenant_a, make_plan)
    person(tenant_a, make_customer, "a@example.com", "9876543210", first="Asha")
    person(tenant_a, make_customer, "b@example.com", "9876543220")
    person(tenant_a, make_customer, "c@example.com", "9876543230")
    c = draft(client, staff)
    marketing(meta)
    call(client, "post", f"/campaigns/{c['id']}/schedule", staff, {})
    by_number["919876543210"] = [ok(WAMID)]
    by_number["919876543220"] = [ok(FAILED_WAMID)]
    assert process(tenant_a) == 3

    # Receipts: Asha's message delivered then read; b's failed later with Meta's limit.
    delivered = json.loads(doc("status_delivered"))
    assert hook(client, json.dumps(delivered).encode()).status_code == 200
    read = json.loads(doc("status_delivered"))
    read["entry"][0]["changes"][0]["value"]["statuses"][0]["status"] = "read"
    assert hook(client, json.dumps(read).encode()).status_code == 200
    assert hook(client, doc("status_failed")).status_code == 200
    report = call(client, "get", f"/campaigns/{c['id']}", staff).json()["report"]
    assert (report["sent"], report["delivered"], report["read"]) == (3, 1, 1)
    assert (report["failed"], report["meta_limited"]) == (1, 1)
    assert recipients(tenant_a)["919876543220"].error == "Not delivered (Meta limit)"

    # One message an hour: a STOP reply from someone still waiting skips them.
    call(client, "patch", "/campaigns/settings", staff, {"whatsapp_hourly_limit": 1})
    second = draft(client, staff, name="Second")
    marketing(meta)
    call(client, "post", f"/campaigns/{second['id']}/schedule", staff, {})
    assert process(tenant_a, minutes=61) == 1
    with tenant_context(tenant_a.tenant):
        waiting = list(
            CampaignRecipient.objects.filter(campaign_id=second["id"], status="queued")
            .order_by("phone")
            .values_list("phone", flat=True)
        )
    assert len(waiting) == 2
    stop = json.loads(doc("inbound_text"))
    stop["entry"][0]["changes"][0]["value"]["messages"][0]["from"] = waiting[0]
    assert hook(client, json.dumps(stop).encode()).status_code == 200
    before = len(sends(meta))
    assert process(tenant_a, minutes=122) == 1
    assert process(tenant_a, minutes=183) == 0
    assert len(sends(meta)) == before + 1 and sends(meta)[-1]["to"] == f"+{waiting[1]}"
    d2 = call(client, "get", f"/campaigns/{second['id']}", staff).json()
    assert d2["status"] == "sent" and (d2["report"]["sent"], d2["report"]["skipped"]) == (2, 1)
    call(client, "patch", "/campaigns/settings", staff, {"whatsapp_hourly_limit": 1000})

    # Network or provider errors: retried after 1, 2, 4, 8 minutes, failed on the fifth try.
    person(tenant_a, make_customer, "d@example.com", "9876543240")
    again = draft(client, staff, name="Again")
    marketing(meta)
    call(client, "post", f"/campaigns/{again['id']}/schedule", staff, {})
    by_number["919876543240"] = [
        (500, b'{"error": {"message": "Service temporarily unavailable", "code": 2}}')
    ] * 5
    when = 200
    for wait in (0, 1, 2, 4, 8):
        when += wait
        process(tenant_a, minutes=when)
    d = recipients(tenant_a)["919876543240"]
    assert d.status == "failed" and d.attempts == 5 and d.message.status == "failed"

    # A rejected token pauses the campaign; the person waits.
    person(tenant_a, make_customer, "e@example.com", "9876543250")
    third = draft(client, staff, name="Third")
    marketing(meta)
    call(client, "post", f"/campaigns/{third['id']}/schedule", staff, {})
    by_number["*"] = [(401, doc("error_token"))]
    assert process(tenant_a, minutes=400) == 0
    t = call(client, "get", f"/campaigns/{third['id']}", staff).json()
    assert t["status"] == "paused" and "access token" in t["last_error"]
    assert t["report"]["queued"] == t["report"]["total"] > 0
    assert (
        call(client, "post", f"/campaigns/{third['id']}/resume", staff).status_code == 409
    )  # account in error


def test_permissions_and_isolation(
    client, shop, tenant_a, tenant_b, make_plan, make_customer, meta
) -> None:
    staff = shop["staff"]
    ready(client, staff, tenant_a, make_plan)
    person(tenant_a, make_customer, "a@example.com", "9876543210")
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"campaigns.campaign.view": "all"})
    viewer = token_for(client, "viewer@alpha.test")
    assert call(client, "get", "/campaigns/whatsapp-templates", viewer).status_code == 403
    c = draft(client, staff)
    assert (
        call(
            client, "patch", "/campaigns/settings", viewer, {"whatsapp_hourly_limit": 5}
        ).status_code
        == 403
    )
    assert (
        call(
            client, "patch", "/campaigns/settings", staff, {"whatsapp_hourly_limit": 0}
        ).status_code
        == 400
    )

    enable(tenant_b, make_plan, modules=("campaigns",), name="campaigns-b")
    bravo = token_for(client, "owner@bravo.test", slug="bravo")
    assert call(client, "get", f"/campaigns/{c['id']}", bravo, slug="bravo").status_code == 404
    with tenant_context(tenant_b.tenant):
        assert not WhatsAppMessage.objects.exists()
        assert sending.readiness("whatsapp")["ready"] is False

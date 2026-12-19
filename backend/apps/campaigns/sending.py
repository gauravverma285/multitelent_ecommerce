"""Email campaigns: drafts, the sending gate, scheduling, batches, tracking and the report.

* Campaigns go out only through the store's own mail server, set and tested. Test sends to
  the staff member's own email work without one (through the platform sender).
* Recipients are worked out when a campaign starts: the segment's customers whose latest email
  choice is "yes". One ``CampaignRecipient`` row each (unique per campaign and email).
* ``process`` (every minute, per store) sends queued recipients in batches of 50 within the
  store's hourly limit. Each batch re-checks consent and the campaign's status first, so an
  unsubscribe, a pause or a cancel stops later batches. A batch that fails on the connection is
  retried next minute; five failures in a row pause the campaign with the error.
* Tracking: an open pixel and click redirects with signed per-recipient tokens (the click
  target is inside the signature). Orders placed within 7 days of a click are credited to the
  latest clicked campaign.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from email.utils import formataddr
from typing import Any

from django.conf import settings as dj
from django.core import signing
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.campaigns import render, whatsapp_sending
from apps.campaigns.models import (
    Campaign,
    CampaignOrder,
    CampaignRecipient,
    CampaignSettings,
    Channel,
    Segment,
)
from apps.campaigns.services import CampaignError, audience, enabled, latest

log = logging.getLogger(__name__)
C = Campaign.Status
RS = CampaignRecipient.Status
BATCH = 50
MAX_FAILURES = 5
TEST_LIMIT = 5  # test sends per store per 10 minutes
ATTRIBUTION_DAYS = 7
OPEN_SALT, CLICK_SALT = "campaigns.open", "campaigns.click"
GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00"
    b",\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


# --- settings and the gate -------------------------------------------------------------------


def get_settings() -> CampaignSettings:
    s = CampaignSettings.objects.first()
    if s is None:
        try:
            with transaction.atomic():
                s = CampaignSettings.objects.create()
        except IntegrityError:
            s = CampaignSettings.objects.get()
    return s


def update_settings(actor: User, data: dict[str, Any]) -> CampaignSettings:
    s = get_settings()
    changes: dict[str, int] = {}
    errors: dict[str, str] = {}
    for key in ("hourly_limit", "whatsapp_hourly_limit"):
        if key not in data:
            continue
        raw = data[key]
        try:
            value = int(str(raw)) if not isinstance(raw, bool) else 0
        except (TypeError, ValueError):
            value = 0
        if not 1 <= value <= 10000:
            errors[key] = "Use a whole number from 1 to 10,000."
        else:
            changes[key] = value
    if errors:
        raise CampaignError("invalid", "Check the highlighted fields.", 400, errors)
    if changes:
        for k, v in changes.items():
            setattr(s, k, v)
        s.save(update_fields=[*changes, "updated_at"])
        audit.record("campaigns.settings_updated", actor=actor, target=s, changes=changes)
    return s


def _domain() -> str | None:
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import require_tenant_id

    return (
        TenantDomain.objects.filter(
            tenant_id=require_tenant_id(),
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )


def _base() -> str:
    domain = _domain()
    return f"{dj.PUBLIC_URL_SCHEME}://{domain}" if domain else ""


def _address() -> str:
    from apps.tax.services import settings_for_tenant

    return settings_for_tenant().address.strip()


def _mail_settings() -> Any:
    from apps.notifications.mail import settings_for_tenant

    return settings_for_tenant()


def readiness(channel: str = Channel.EMAIL) -> dict[str, Any]:
    """Whether campaigns of a channel can be sent, and why not. Email test sends work either
    way."""
    if channel == Channel.WHATSAPP:
        return whatsapp_sending.readiness()
    problems: list[str] = []
    m = _mail_settings()
    if not (m.enabled and m.host and m.last_test_ok):
        problems.append(
            "Set up the store's own email server and send a test from Settings → Email. "
            "Campaigns are never sent through the shared platform sender."
        )
    if not _address():
        problems.append(
            "Add the store's postal address (Settings → Tax, registered address). "
            "Every campaign email shows it."
        )
    if not _domain():
        problems.append("The store needs a verified web address for the links in the email.")
    return {"ready": not problems, "problems": problems}


# --- drafts ----------------------------------------------------------------------------------


def _clean(data: dict[str, Any], campaign: Campaign | None) -> dict[str, Any]:
    errors: dict[str, str] = {}
    out: dict[str, Any] = {}
    if "name" in data or campaign is None:
        name = str(data.get("name") or "").strip()[:120]
        if not name:
            errors["name"] = "Give the campaign a name (only staff see it)."
        out["name"] = name
    channel = campaign.channel if campaign is not None else Channel.EMAIL
    if campaign is None and "channel" in data:
        if data["channel"] not in Channel.values:
            errors["channel"] = "Choose email or WhatsApp."
        else:
            channel = out["channel"] = data["channel"]
    if channel == Channel.WHATSAPP:
        whatsapp_sending.clean(data, out, errors)
    for key, high in (("subject", 150), ("preheader", 150)):
        if key in data:
            out[key] = str(data.get(key) or "").strip()[:high]
    if "segment" in data:
        seg = data.get("segment")
        if seg in (None, ""):
            out["segment"] = None
        else:
            try:
                out["segment"] = Segment.objects.get(pk=seg)
            except (Segment.DoesNotExist, ValueError, TypeError, Exception):
                errors["segment"] = "Choose a segment."
    if "blocks" in data:
        try:
            out["blocks"] = render.clean_blocks(data.get("blocks"))
        except render.BlockError as exc:
            errors.update(exc.fields)
    if errors:
        raise CampaignError("invalid", "Check the highlighted fields.", 400, errors)
    return out


def save_draft(actor: User, data: dict[str, Any], campaign: Campaign | None = None) -> Campaign:
    if campaign is not None and campaign.status != C.DRAFT:
        raise CampaignError("not_draft", "Only a draft can be changed. Unschedule it first.", 409)
    values = _clean(data, campaign)
    c = campaign or Campaign(created_by_id=actor.pk)
    for k, v in values.items():
        setattr(c, k, v)
    c.save()
    audit.record(
        "campaigns.campaign_saved", actor=actor, target=c, changes={"fields": sorted(values)}
    )
    return c


def delete_draft(actor: User, campaign: Campaign) -> None:
    if campaign.status != C.DRAFT:
        raise CampaignError("not_draft", "Only a draft can be deleted.", 409)
    audit.record(
        "campaigns.campaign_deleted", actor=actor, target=campaign, changes={"name": campaign.name}
    )
    campaign.delete()


# --- rendering -------------------------------------------------------------------------------


def _context(
    *, recipient: CampaignRecipient | None = None, cache_: dict | None = None, preview: bool
) -> render.Context:
    from core.tenant_context import current_tenant

    tenant = current_tenant()
    base = _base()
    ctx = render.Context(
        store=tenant.name if tenant else "Store",
        base=base,
        address=_address() or "(the store's postal address)",
        preview=preview,
    )
    if cache_ is not None:
        ctx._cache = cache_
    if recipient is not None and base:
        rid = str(recipient.pk)
        ctx.link = lambda url: (
            f"{base}/api/v1/store/campaigns/click?t="
            + signing.dumps({"r": rid, "u": url}, salt=CLICK_SALT, compress=True)
        )
        ctx.open_pixel_url = f"{base}/api/v1/store/campaigns/open?t=" + signing.dumps(
            rid, salt=OPEN_SALT
        )
        ctx.unsubscribe_url = f"{base}/unsubscribe?token={unsubscribe_token(recipient)}"
    return ctx


def preview(data: dict[str, Any]) -> dict[str, str]:
    """Render the editor's current content (validated, not saved)."""
    try:
        blocks = render.clean_blocks(data.get("blocks", []))
    except render.BlockError as exc:
        raise CampaignError("invalid", "Check the highlighted blocks.", 400, exc.fields) from exc
    subject = str(data.get("subject") or "").strip()[:150]
    pre = str(data.get("preheader") or "").strip()[:150]
    html, text = render.render(subject, pre, blocks, _context(preview=True))
    return {"html": html, "text": text}


def _message(
    subject: str,
    html: str,
    text: str,
    to: str,
    *,
    from_email: str,
    reply_to: str = "",
    unsubscribe_api: str = "",
) -> EmailMultiAlternatives:
    headers: dict[str, str] = {}
    if unsubscribe_api:
        headers["List-Unsubscribe"] = f"<{unsubscribe_api}>"
        headers["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text,
        from_email=from_email,
        to=[to],
        reply_to=[reply_to] if reply_to else None,
        headers=headers,
    )
    msg.attach_alternative(html, "text/html")
    return msg


def _store_from(m: Any, store: str) -> str:
    from apps.notifications.mail import _clean_name

    return formataddr((_clean_name(m.from_name or store), m.from_email or m.username))


def send_test(actor: User, campaign: Campaign) -> dict[str, str]:
    """Send the campaign to the staff member's own email, marked as a test."""
    if campaign.channel != Channel.EMAIL:
        raise CampaignError("invalid", "Test sends are for email campaigns.", 400)
    from apps.notifications.mail import (
        StoreSMTPBackend,
        _clean_name,
        _config,
        friendly_error,
        platform_from_address,
    )
    from core.tenant_context import current_tenant, require_tenant_id

    if not campaign.subject:
        raise CampaignError("invalid", "Add a subject first.", 400, {"subject": "Add a subject."})
    if not campaign.blocks:
        raise CampaignError("invalid", "Add some content first.", 400, {"blocks": "Add a block."})
    key = f"campaign-test:{require_tenant_id()}"
    cache.add(key, 0, timeout=600)
    if cache.incr(key) > TEST_LIMIT:
        raise CampaignError(
            "rate_limited", "Too many test emails. Try again in a few minutes.", 429
        )
    tenant = current_tenant()
    store = tenant.name if tenant else "Store"
    html, text = render.render(
        campaign.subject, campaign.preheader, campaign.blocks, _context(preview=True)
    )
    m = _mail_settings()
    subject = f"[Test] {campaign.subject}"
    if m.enabled and m.host:
        msg = _message(
            subject, html, text, actor.email, from_email=_store_from(m, store), reply_to=m.reply_to
        )
        try:
            StoreSMTPBackend(_config(m)).send_messages([msg])
        except Exception as exc:
            raise CampaignError("send_failed", friendly_error(exc), 400) from exc
        via = "store"
    else:
        msg = _message(
            subject,
            html,
            text,
            actor.email,
            from_email=formataddr((_clean_name(store), platform_from_address())),
        )
        msg.connection = get_connection()
        msg.send()
        via = "platform"
    audit.record("campaigns.test_sent", actor=actor, target=campaign, changes={"via": via})
    return {"sent_to": actor.email, "via": via}


# --- scheduling and status -------------------------------------------------------------------


def _locked(campaign: Campaign) -> Campaign:
    return Campaign.objects.select_for_update().get(pk=campaign.pk)


@transaction.atomic
def schedule(actor: User, campaign: Campaign, send_at: Any = None) -> Campaign:
    c = _locked(campaign)
    if c.status != C.DRAFT:
        raise CampaignError("not_draft", "Only a draft can be scheduled.", 409)
    gate = readiness(c.channel)
    if not gate["ready"]:
        raise CampaignError("not_ready", " ".join(gate["problems"]), 409)
    errors: dict[str, str] = {}
    if c.channel == Channel.WHATSAPP:
        errors.update(whatsapp_sending.check_before_sending(c))
    else:
        if not c.subject:
            errors["subject"] = "Add a subject."
        if not c.blocks:
            errors["blocks"] = "Add at least one block."
        try:
            render.clean_blocks(c.blocks)  # products or coupons may have changed since saving
        except render.BlockError as exc:
            errors.update(exc.fields)
    now = timezone.now()
    if send_at is not None and send_at > now + timedelta(days=365):
        errors["send_at"] = "Choose a time within a year."
    if errors:
        raise CampaignError("invalid", "Check the highlighted fields.", 400, errors)
    c.status = C.SCHEDULED
    c.send_at = max(send_at or now, now)
    c.scheduled_by_id = actor.pk
    c.failures, c.last_error = 0, ""
    c.save()
    audit.record(
        "campaigns.campaign_scheduled",
        actor=actor,
        target=c,
        changes={"send_at": c.send_at.isoformat()},
    )
    return c


@transaction.atomic
def change_status(actor: User, campaign: Campaign, action: str) -> Campaign:
    c = _locked(campaign)
    allowed = {
        "unschedule": ({C.SCHEDULED}, C.DRAFT),
        "pause": ({C.SENDING}, C.PAUSED),
        "resume": ({C.PAUSED}, C.SENDING),
        "cancel": ({C.SCHEDULED, C.SENDING, C.PAUSED}, C.CANCELLED),
    }
    if action not in allowed:
        raise CampaignError("invalid", "Unknown action.", 400)
    sources, target = allowed[action]
    if c.status not in sources:
        raise CampaignError(
            "bad_status", f"A {c.get_status_display().lower()} campaign cannot do that.", 409
        )
    if action == "resume":
        gate = readiness(c.channel)
        if not gate["ready"]:
            raise CampaignError("not_ready", " ".join(gate["problems"]), 409)
        c.failures, c.last_error = 0, ""
    if action == "unschedule":
        c.send_at = None
    if action == "cancel":
        c.recipients.filter(status=RS.QUEUED).update(
            status=RS.SKIPPED, error="Cancelled", updated_at=timezone.now()
        )
        c.finished_at = timezone.now()
    c.status = target
    c.save()
    audit.record(f"campaigns.campaign_{action}", actor=actor, target=c, changes={})
    return c


def _start(c: Campaign, now: Any) -> int:
    """Work out the recipients (the segment, plus email opt-in) and start sending."""
    rules = list(c.segment.rules) if c.segment_id and c.segment else []
    rules.append({"rule": "consent", "channel": Channel.EMAIL})
    people = audience(rules, now).values_list("pk", "email")
    made = 0
    batch: list[CampaignRecipient] = []
    for pk, email in people.iterator(chunk_size=1000):
        batch.append(
            CampaignRecipient(tenant_id=c.tenant_id, campaign=c, customer_id=pk, email=email)
        )
        if len(batch) >= 1000:
            made += len(CampaignRecipient.objects.bulk_create(batch, ignore_conflicts=True))
            batch = []
    if batch:
        made += len(CampaignRecipient.objects.bulk_create(batch, ignore_conflicts=True))
    c.status, c.started_at = C.SENDING, now
    c.save(update_fields=["status", "started_at", "updated_at"])
    if not c.recipients.exists():
        c.status, c.finished_at = C.SENT, now
        c.save(update_fields=["status", "finished_at", "updated_at"])
    return made


def _sent_last_hour(now: Any) -> int:
    return CampaignRecipient.objects.filter(
        campaign__channel=Channel.EMAIL, status=RS.SENT, sent_at__gt=now - timedelta(hours=1)
    ).count()


def process(now: Any = None) -> int:
    """Every minute, for the current store: start due campaigns and send what the hourly limit
    allows. Returns the emails sent."""
    if not enabled():
        return 0
    now = now or timezone.now()
    for pk in Campaign.objects.filter(status=C.SCHEDULED, send_at__lte=now).values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            c = (
                Campaign.objects.select_for_update(skip_locked=True)
                .filter(pk=pk, status=C.SCHEDULED)
                .first()
            )
            if c is not None:
                gate = readiness(c.channel)
                if not gate["ready"]:
                    c.status, c.last_error = C.PAUSED, " ".join(gate["problems"])[:255]
                    c.save(update_fields=["status", "last_error", "updated_at"])
                elif c.channel == Channel.WHATSAPP:
                    whatsapp_sending.start(c, now)
                else:
                    _start(c, now)
    s = get_settings()
    return _send_channel(Channel.EMAIL, s.hourly_limit, _sent_last_hour, _batch, now) + (
        _send_channel(
            Channel.WHATSAPP,
            s.whatsapp_hourly_limit,
            whatsapp_sending.sent_last_hour,
            whatsapp_sending.batch,
            now,
        )
    )


def _send_channel(channel: str, limit: int, sent_last_hour: Any, batch: Any, now: Any) -> int:
    sent = 0
    for pk in (
        Campaign.objects.filter(status=C.SENDING, channel=channel)
        .order_by("started_at")
        .values_list("pk", flat=True)
    ):
        while True:
            allowance = limit - sent_last_hour(now)
            if allowance <= 0:
                return sent
            n, more = batch(pk, min(BATCH, allowance), now)
            sent += n
            if not more:
                break
    return sent


def _batch(pk: Any, size: int, now: Any) -> tuple[int, bool]:
    """Send one batch of one campaign. Returns (sent, keep going with this campaign)."""
    from apps.notifications.mail import StoreSMTPBackend, _config, friendly_error
    from core.tenant_context import current_tenant

    with transaction.atomic():
        c = Campaign.objects.select_for_update(skip_locked=True).filter(pk=pk).first()
        if c is None or c.status != C.SENDING:
            return 0, False  # paused, cancelled, or another worker has it
        queued = list(c.recipients.filter(status=RS.QUEUED).order_by("created_at", "id")[:size])
        if not queued:
            c.status, c.finished_at = C.SENT, now
            c.save(update_fields=["status", "finished_at", "updated_at"])
            return 0, False
        # Consent may have changed since the campaign started: check each person now.
        send: list[CampaignRecipient] = []
        for r in queued:
            entry = latest(Channel.EMAIL, r.email)
            if entry is None or not entry.granted:
                r.status, r.error = RS.SKIPPED, "Unsubscribed before sending"
                r.save(update_fields=["status", "error", "updated_at"])
            else:
                send.append(r)
        if not send:
            return 0, True
        tenant = current_tenant()
        store = tenant.name if tenant else "Store"
        m = _mail_settings()
        shared: dict[str, Any] = {}
        messages = []
        for r in send:
            ctx = _context(recipient=r, cache_=shared, preview=False)
            html, text = render.render(c.subject, c.preheader, c.blocks, ctx)
            messages.append(
                _message(
                    c.subject,
                    html,
                    text,
                    r.email,
                    from_email=_store_from(m, store),
                    reply_to=m.reply_to,
                    unsubscribe_api=(
                        f"{ctx.base}/api/v1/store/marketing/one-click?token={unsubscribe_token(r)}"
                    ),
                )
            )
        try:
            if not (m.enabled and m.host):
                raise RuntimeError("The store's email server is turned off.")
            results = StoreSMTPBackend(_config(m)).send_each(messages)
        except Exception as exc:  # the server is down or refused the connection: retry later
            c.failures += 1
            c.last_error = (friendly_error(exc) if not isinstance(exc, RuntimeError) else str(exc))[
                :255
            ]
            if c.failures >= MAX_FAILURES:
                c.status = C.PAUSED
                c.last_error = f"Paused after {MAX_FAILURES} failed tries: {c.last_error}"[:255]
            c.save(update_fields=["failures", "last_error", "status", "updated_at"])
            log.warning("campaign batch failed campaign=%s: %s", c.pk, type(exc).__name__)
            return 0, False
        sent = 0
        for r, result in zip(send, results, strict=True):
            if result is None:
                r.status, r.sent_at, r.error = RS.SENT, now, ""
                sent += 1
            else:
                r.status, r.error = RS.FAILED, friendly_error(result)[:255]
            r.save(update_fields=["status", "sent_at", "error", "updated_at"])
        if c.failures or c.last_error:
            c.failures, c.last_error = 0, ""
            c.save(update_fields=["failures", "last_error", "updated_at"])
        return sent, True


# --- unsubscribe, tracking and attribution ---------------------------------------------------


def unsubscribe_token(r: CampaignRecipient) -> str:
    """The store's unsubscribe token (``promotions.unsubscribe``), naming the recipient too."""
    from apps.promotions.services import UNSUBSCRIBE_SALT

    return signing.dumps(
        {"u": str(r.customer_id or ""), "t": str(r.tenant_id), "c": str(r.pk)},
        salt=UNSUBSCRIBE_SALT,
    )


def mark_unsubscribed(recipient_id: Any) -> None:
    CampaignRecipient.objects.filter(pk=recipient_id, unsubscribed_at__isnull=True).update(
        unsubscribed_at=timezone.now()
    )


def _recipient(token: str, salt: str) -> tuple[CampaignRecipient | None, Any]:
    try:
        data = signing.loads(token, salt=salt)
    except signing.BadSignature:
        return None, None
    rid = data.get("r") if isinstance(data, dict) else data
    try:
        r = CampaignRecipient.objects.filter(pk=rid).first()
    except Exception:
        r = None
    return r, data


def record_open(token: str) -> None:
    r, _ = _recipient(token, OPEN_SALT)
    if r is not None and r.opened_at is None:
        CampaignRecipient.objects.filter(pk=r.pk, opened_at__isnull=True).update(
            opened_at=timezone.now()
        )


def record_click(token: str) -> str | None:
    """The destination for a click link, or None when the link is not valid for this store."""
    r, data = _recipient(token, CLICK_SALT)
    if r is None or not isinstance(data, dict):
        return None
    url = render.clean_url(data.get("u"))
    if url is None or url.startswith("/"):
        return None
    now = timezone.now()
    CampaignRecipient.objects.filter(pk=r.pk).update(last_clicked_at=now, updated_at=now)
    CampaignRecipient.objects.filter(pk=r.pk, clicked_at__isnull=True).update(clicked_at=now)
    CampaignRecipient.objects.filter(pk=r.pk, opened_at__isnull=True).update(opened_at=now)
    return url


def attribute(order: Any) -> CampaignOrder | None:
    """Credit an order to the campaign last clicked within 7 days by its customer or email."""
    since = order.created_at - timedelta(days=ATTRIBUTION_DAYS)
    who = Q(email=order.email)
    if order.customer_id:
        who |= Q(customer_id=order.customer_id)
    r = (
        CampaignRecipient.objects.filter(
            who, last_clicked_at__gte=since, last_clicked_at__lte=order.created_at
        )
        .order_by("-last_clicked_at")
        .first()
    )
    if r is None:
        return None
    try:
        with transaction.atomic():
            return CampaignOrder.objects.create(campaign_id=r.campaign_id, recipient=r, order=order)
    except IntegrityError:
        return None


def report(c: Campaign) -> dict[str, Any]:
    from decimal import Decimal

    if c.channel == Channel.WHATSAPP:
        return whatsapp_sending.report(c)

    from apps.orders.models import Order

    rows = c.recipients.aggregate(
        total=Count("id"),
        queued=Count("id", filter=Q(status=RS.QUEUED)),
        sent=Count("id", filter=Q(status=RS.SENT)),
        failed=Count("id", filter=Q(status=RS.FAILED)),
        skipped=Count("id", filter=Q(status=RS.SKIPPED)),
        opened=Count("id", filter=Q(opened_at__isnull=False)),
        clicked=Count("id", filter=Q(clicked_at__isnull=False)),
        unsubscribed=Count("id", filter=Q(unsubscribed_at__isnull=False)),
    )
    orders = Order.objects.filter(campaign_credit__campaign=c).exclude(
        status__in=[Order.Status.CANCELLED, Order.Status.PENDING_PAYMENT]
    )
    money = orders.aggregate(
        n=Count("id"), revenue=Sum(F("total") - F("refunded_total") - F("cancelled_total"))
    )
    return {
        **rows,
        "orders": money["n"] or 0,
        "revenue": money["revenue"] or Decimal("0.00"),
        "delivered": 0,
        "read": 0,
        "meta_limited": 0,
        "failure_reasons": [],
    }


def customers_reachable(segment: Segment | None, channel: str = Channel.EMAIL) -> int:
    if channel == Channel.WHATSAPP:
        return whatsapp_sending.reachable(segment)
    rules = list(segment.rules) if segment else []
    rules.append({"rule": "consent", "channel": Channel.EMAIL})
    return audience(rules).count()

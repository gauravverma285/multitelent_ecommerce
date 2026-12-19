"""WhatsApp campaigns (Phase 14 step 8): approved MARKETING templates sent through the store's
Phase 13 WhatsApp account to customers who agreed to WhatsApp offers.

Built to Meta's published documentation (Cloud API messages, message templates and the error
codes page, read 2026-12-18 and 2026-12-19); not yet verified with live keys.

- Recipients are fixed when a campaign starts: the segment's customers whose latest WhatsApp
  marketing choice is "yes", one message per number. Order-update consent does not count.
- Each batch re-checks the campaign's status and every person's latest choice.
- Account-wide limits (codes 4, 80007, 130429) and provider or network errors leave the person
  waiting and try again after 1, 2, 4, then 8 minutes (Phase 13's rule); the fifth failure marks
  them failed. A rejected token pauses the campaign.
- Meta's per-person marketing limit (131049) is recorded as "Not delivered (Meta limit)" and not
  retried. A person who stopped this business's marketing messages in WhatsApp (131050) is
  recorded as a "no" for WhatsApp offers. Both can come back at once or later in the webhook.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from apps.campaigns.models import Campaign, CampaignRecipient, Channel, MarketingConsent, Segment
from apps.campaigns.services import CampaignError, audience, is_opted_in, record

log = logging.getLogger(__name__)

C = Campaign.Status
RS = CampaignRecipient.Status
MAX_ATTEMPTS = 5
MAX_PARAMS = 10
META_LIMIT = "Not delivered (Meta limit)"
OPTED_OUT = "They stopped this store's marketing messages in WhatsApp"

PARAMS: dict[str, str] = {
    "customer_name": "Customer's first name",
    "store_name": "Store name",
    "coupon_code": "Coupon code",
    "store_link": "Store web address",
}
PARAM_CHOICES = list(PARAMS.items())

_TEMPLATE = re.compile(r"^[a-z0-9_]{1,512}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")


# --- readiness and templates -------------------------------------------------------------------


def readiness() -> dict[str, Any]:
    from apps.whatsapp import services as wa

    problems: list[str] = []
    if not wa.module_on():
        problems.append("Turn on the WhatsApp module (Settings → Modules).")
    elif wa.active_account() is None:
        problems.append(
            "Connect and test the store's WhatsApp account, then choose it in Settings → "
            "Integrations → WhatsApp."
        )
    return {"ready": not problems, "problems": problems}


def marketing_templates() -> list[Any]:
    """The account's templates Meta approved in the MARKETING category."""
    from apps.whatsapp import services as wa

    try:
        found = wa.templates()
    except wa.WhatsAppServiceError as exc:
        raise CampaignError(exc.code, exc.detail, exc.status) from exc
    return [t for t in found if t.category.upper() == "MARKETING"]


def clean(data: dict[str, Any], out: dict[str, Any], errors: dict[str, str]) -> None:
    """The WhatsApp fields of a draft (shape only; the template is checked when scheduling)."""
    if "template" in data:
        name = str(data.get("template") or "").strip()
        if name and not _TEMPLATE.match(name):
            errors["template"] = "Choose one of the approved templates."
        out["template"] = name
    if "language" in data:
        lang = str(data.get("language") or "").strip()
        if lang and not _LANGUAGE.match(lang):
            errors["language"] = "Use a language code like en or en_US."
        out["language"] = lang
    if "params" in data:
        params = data.get("params")
        if not isinstance(params, list) or any(p not in PARAMS for p in params):
            errors["params"] = "Choose a value from the list for each placeholder."
        elif len(params) > MAX_PARAMS:
            errors["params"] = f"At most {MAX_PARAMS} values."
        else:
            out["params"] = list(params)
    if "coupon_code" in data:
        from apps.promotions.models import Coupon

        code = str(data.get("coupon_code") or "").strip().upper()[:40]
        if code and not Coupon.objects.filter(code=code, is_active=True).exists():
            errors["coupon_code"] = "Enter the code of an active coupon."
        out["coupon_code"] = code


def check_before_sending(c: Campaign) -> dict[str, str]:
    """Errors that stop a WhatsApp campaign from being scheduled. Asks Meta for the account's
    templates, so a template that is no longer approved is caught before anyone is queued."""
    from apps.promotions.models import Coupon

    errors: dict[str, str] = {}
    if not c.template or not c.language:
        errors["template"] = "Choose an approved marketing template."
        return errors
    if "coupon_code" in c.params:
        if not c.coupon_code:
            errors["coupon_code"] = "The template uses a coupon code: enter one."
        elif not Coupon.objects.filter(code=c.coupon_code, is_active=True).exists():
            errors["coupon_code"] = "Enter the code of an active coupon."
    template = next(
        (t for t in marketing_templates() if t.name == c.template and t.language == c.language),
        None,
    )
    if template is None:
        errors["template"] = (
            "This template is not an approved marketing template any more. Load the approved "
            "templates and choose again."
        )
    elif template.params != len(c.params):
        errors["params"] = (
            f"The template has {template.params} placeholder(s); choose a value for each."
        )
    return errors


# --- recipients ---------------------------------------------------------------------------------


def _latest_number() -> Subquery:
    return Subquery(
        MarketingConsent.objects.filter(channel=Channel.WHATSAPP, customer=OuterRef("pk"))
        .order_by("-created_at", "-id")
        .values("address")[:1]
    )


def reachable(segment: Segment | None) -> int:
    rules = list(segment.rules) if segment else []
    rules.append({"rule": "consent", "channel": Channel.WHATSAPP})
    return audience(rules).count()


def start(c: Campaign, now: Any) -> None:
    rules = list(c.segment.rules) if c.segment_id and c.segment else []
    rules.append({"rule": "consent", "channel": Channel.WHATSAPP})
    people = audience(rules, now).annotate(_number=_latest_number()).values_list("pk", "_number")
    batch: list[CampaignRecipient] = []
    for pk, number in people.iterator(chunk_size=1000):
        if not number:
            continue
        batch.append(
            CampaignRecipient(tenant_id=c.tenant_id, campaign=c, customer_id=pk, phone=number)
        )
        if len(batch) >= 1000:
            CampaignRecipient.objects.bulk_create(batch, ignore_conflicts=True)
            batch = []
    if batch:
        CampaignRecipient.objects.bulk_create(batch, ignore_conflicts=True)
    c.status, c.started_at = C.SENDING, now
    c.save(update_fields=["status", "started_at", "updated_at"])
    if not c.recipients.exists():
        c.status, c.finished_at = C.SENT, now
        c.save(update_fields=["status", "finished_at", "updated_at"])


def sent_last_hour(now: Any) -> int:
    return CampaignRecipient.objects.filter(
        campaign__channel=Channel.WHATSAPP, status=RS.SENT, sent_at__gt=now - timedelta(hours=1)
    ).count()


# --- sending ------------------------------------------------------------------------------------


def _values(c: Campaign, r: CampaignRecipient, store: str, base: str) -> list[str]:
    first = ""
    if r.customer_id:
        from apps.accounts.models import User

        first = (
            User.objects.filter(pk=r.customer_id).values_list("first_name", flat=True).first() or ""
        )
    known = {
        "customer_name": first.strip() or "there",
        "store_name": store,
        "coupon_code": c.coupon_code,
        "store_link": base,
    }
    return [str(known.get(p, ""))[:1000] for p in c.params]


def _message(c: Campaign, r: CampaignRecipient, account: Any, values: list[str]) -> Any:
    """The WhatsAppMessage for this person (made once; retries reuse it)."""
    from apps.whatsapp.models import WhatsAppMessage

    if r.message_id:
        return WhatsAppMessage.objects.get(pk=r.message_id)
    try:
        with transaction.atomic():
            m = WhatsAppMessage.objects.create(
                account=account,
                customer_id=r.customer_id,
                phone=r.phone,
                event="campaign",
                template=c.template,
                language=c.language,
                params=values,
                key=f"campaign:{c.pk}:{r.phone}"[:120],
            )
    except IntegrityError:
        m = WhatsAppMessage.objects.get(key=f"campaign:{c.pk}:{r.phone}"[:120])
    r.message = m
    return m


def _set_message(m: Any, **fields: Any) -> None:
    from apps.whatsapp.models import WhatsAppMessage

    WhatsAppMessage.objects.filter(pk=m.pk).update(**fields, updated_at=timezone.now())


def batch(pk: Any, size: int, now: Any) -> tuple[int, bool]:
    """Send one batch of one WhatsApp campaign. Returns (sent, keep going with it)."""
    from apps.integrations import http
    from apps.integrations import services as integrations
    from apps.whatsapp import driver
    from apps.whatsapp import services as wa
    from apps.whatsapp.models import WhatsAppMessage
    from core.tenant_context import current_tenant

    MS = WhatsAppMessage.Status
    with transaction.atomic():
        c = Campaign.objects.select_for_update(skip_locked=True).filter(pk=pk).first()
        if c is None or c.status != C.SENDING:
            return 0, False
        waiting = c.recipients.filter(status=RS.QUEUED)
        due = list(
            waiting.filter(Q(next_try_at__isnull=True) | Q(next_try_at__lte=now)).order_by(
                "created_at", "id"
            )[:size]
        )
        if not due:
            if not waiting.exists():
                c.status, c.finished_at = C.SENT, now
                c.save(update_fields=["status", "finished_at", "updated_at"])
            return 0, False  # nothing due yet: the rest wait for their retry time
        account = wa.active_account()
        if account is None:
            c.status = C.PAUSED
            c.last_error = "Paused: the store's WhatsApp account is not active any more."
            c.save(update_fields=["status", "last_error", "updated_at"])
            return 0, False
        conn = integrations.connection(account)
        tenant = current_tenant()
        store = tenant.name if tenant else ""
        from apps.campaigns.sending import _base

        base = _base()
        sent = 0
        for r in due:
            if not is_opted_in(Channel.WHATSAPP, r.phone):
                r.status, r.error = RS.SKIPPED, "Turned WhatsApp offers off before sending"
                r.save(update_fields=["status", "error", "updated_at"])
                continue
            values = _values(c, r, store, base)
            m = _message(c, r, account, values)
            r.attempts += 1
            try:
                provider_id = driver.send_template(conn, r.phone, c.template, c.language, values)
            except driver.WhatsAppError as exc:
                if exc.auth:
                    integrations.mark_error(account, exc.detail)
                    r.attempts -= 1  # not this person's fault
                    r.save(update_fields=["message", "attempts", "updated_at"])
                    c.status, c.last_error = C.PAUSED, f"Paused: {exc.detail}"[:255]
                    c.save(update_fields=["status", "last_error", "updated_at"])
                    return sent, False
                if exc.meta_code in (driver.META_LIMIT_CODE, driver.MARKETING_OPT_OUT_CODE):
                    _not_delivered(r, m, exc.meta_code, exc.detail)
                    continue
                if exc.retry:
                    stop = exc.meta_code in driver.ACCOUNT_LIMIT_CODES
                    _retry_later(r, m, exc.detail, now)
                    if stop:
                        return sent, False  # the whole account is limited: wait for next run
                    continue
                _fail(r, m, exc.detail)
                continue
            except http.ProviderUnreachable as exc:
                _retry_later(r, m, str(exc), now)
                continue
            _set_message(
                m, status=MS.ACCEPTED, provider_message_id=provider_id[:200], sent_at=now, error=""
            )
            r.status, r.sent_at, r.error, r.next_try_at = RS.SENT, now, "", None
            r.save(
                update_fields=[
                    "status",
                    "sent_at",
                    "error",
                    "next_try_at",
                    "message",
                    "attempts",
                    "updated_at",
                ]
            )
            sent += 1
        return sent, True


def _retry_later(r: CampaignRecipient, m: Any, detail: str, now: Any) -> None:
    if r.attempts >= MAX_ATTEMPTS:
        _fail(r, m, detail)
        return
    _set_message(m, error=detail[:300], attempts=r.attempts)
    r.error = detail[:255]
    r.next_try_at = now + timedelta(minutes=2 ** (r.attempts - 1))
    r.save(update_fields=["error", "next_try_at", "message", "attempts", "updated_at"])


def _fail(r: CampaignRecipient, m: Any, detail: str) -> None:
    from apps.whatsapp.models import WhatsAppMessage

    _set_message(m, status=WhatsAppMessage.Status.FAILED, error=detail[:300], attempts=r.attempts)
    r.status, r.error, r.next_try_at = RS.FAILED, detail[:255], None
    r.save(update_fields=["status", "error", "next_try_at", "message", "attempts", "updated_at"])


def _not_delivered(r: CampaignRecipient, m: Any, code: int, detail: str) -> None:
    from apps.whatsapp import driver

    if code == driver.MARKETING_OPT_OUT_CODE:
        record(Channel.WHATSAPP, r.phone, False, MarketingConsent.Source.WHATSAPP)
        _fail(r, m, OPTED_OUT)
    else:
        _fail(r, m, META_LIMIT)


def on_failed_status(message: Any, code: int | None) -> None:
    """The webhook said a campaign message failed (called by the WhatsApp webhook)."""
    from apps.whatsapp import driver

    r = CampaignRecipient.objects.filter(message=message).first()
    if r is None:
        return
    if code == driver.MARKETING_OPT_OUT_CODE:
        record(Channel.WHATSAPP, r.phone, False, MarketingConsent.Source.WHATSAPP)
        error = OPTED_OUT
    elif code == driver.META_LIMIT_CODE:
        error = META_LIMIT
    else:
        error = (message.error or "Not delivered")[:255]
    r.status, r.error = RS.FAILED, error
    r.save(update_fields=["status", "error", "updated_at"])


# --- report -------------------------------------------------------------------------------------


def report(c: Campaign) -> dict[str, Any]:
    from apps.whatsapp.models import WhatsAppMessage

    MS = WhatsAppMessage.Status
    rows = c.recipients.aggregate(
        total=Count("id"),
        queued=Count("id", filter=Q(status=RS.QUEUED)),
        sent=Count("id", filter=Q(sent_at__isnull=False)),  # accepted by Meta
        failed=Count("id", filter=Q(status=RS.FAILED)),
        skipped=Count("id", filter=Q(status=RS.SKIPPED)),
        delivered=Count("id", filter=Q(message__status__in=[MS.DELIVERED, MS.READ])),
        read=Count("id", filter=Q(message__status=MS.READ)),
        meta_limited=Count("id", filter=Q(status=RS.FAILED, error=META_LIMIT)),
    )
    reasons = (
        c.recipients.filter(status=RS.FAILED)
        .values("error")
        .annotate(n=Count("id"))
        .order_by("-n", "error")[:5]
    )
    return {
        **rows,
        "opened": 0,
        "clicked": 0,
        "unsubscribed": 0,
        "orders": 0,
        "revenue": "0.00",
        "failure_reasons": [
            {"reason": x["error"] or "Not delivered", "count": x["n"]} for x in reasons
        ],
    }

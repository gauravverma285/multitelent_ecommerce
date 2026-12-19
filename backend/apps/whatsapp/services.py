"""WhatsApp order updates: settings, consent, which events send what, the message log, and
Meta's webhook (delivery receipts and STOP replies).

Nothing is sent unless the module is on, the store's WhatsApp account passed its test and is
enabled, the event is switched on with a template, and the customer's number opted in.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

from django.conf import settings as django_settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.integrations import http
from apps.integrations import services as integrations
from apps.integrations.models import IntegrationAccount, IntegrationCall
from apps.whatsapp import driver
from apps.whatsapp.models import WhatsAppConsent, WhatsAppMessage, WhatsAppSettings
from core.tenant_context import current_tenant, require_tenant_id

MS = WhatsAppMessage.Status
RECEIVER_PATH = "/api/v1/store/whatsapp-webhook"
MAX_ATTEMPTS = 5

EVENTS: dict[str, str] = {
    "order_confirmed": "Order confirmed",
    "shipped": "Shipped",
    "out_for_delivery": "Out for delivery",
    "delivered": "Delivered",
    "delivery_failed": "Delivery attempt failed",
    "refund_issued": "Refund issued",
}

PARAMS: dict[str, str] = {
    "customer_name": "Customer name",
    "order_number": "Order number",
    "amount": "Amount (order total, or the refund)",
    "courier": "Courier",
    "awb": "Tracking number (AWB)",
    "tracking_link": "Order page link",
    "store_name": "Store name",
}

_TEMPLATE = re.compile(r"^[a-z0-9_]{1,512}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")
_STOP = frozenset({"STOP", "STOP ALL", "UNSUBSCRIBE", "OPT OUT", "OPTOUT"})
_RANK = {MS.QUEUED: 0, MS.ACCEPTED: 1, MS.SENT: 2, MS.DELIVERED: 3, MS.READ: 4}


class WhatsAppServiceError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


# ---------------------------------------------------------------------------
# Phone numbers
# ---------------------------------------------------------------------------
def normalize_phone(raw: Any, default_country: str = "91") -> str | None:
    """E.164 digits without "+" (WhatsApp's ``wa_id`` form), or None when it cannot be one.

    Indian numbers may be typed as 10 digits, with a leading 0, or with 91 / +91; numbers of
    other countries need their "+" and country code.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    plus = text.startswith("+") or text.startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.startswith("00"):
        digits = digits[2:]
    if not plus:
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10 and default_country == "91" and digits[0] in "6789":
            digits = default_country + digits
        elif len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
            pass
        else:
            return None
    if not 8 <= len(digits) <= 15 or digits.startswith("0"):
        return None
    if digits.startswith("91") and (len(digits) != 12 or digits[2] not in "6789"):
        return None
    return digits


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def module_on() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("whatsapp")


def get_settings() -> WhatsAppSettings:
    found = WhatsAppSettings.objects.select_related("account").first()
    if found:
        return found
    try:
        with transaction.atomic():
            return WhatsAppSettings.objects.create()
    except IntegrityError:
        return WhatsAppSettings.objects.select_related("account").get()


def _events(raw: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Every event, with defaults for the ones never saved."""
    raw = raw or {}
    out = {}
    for code in EVENTS:
        e = raw.get(code) if isinstance(raw.get(code), dict) else {}
        out[code] = {
            "enabled": bool(e.get("enabled")),
            "template": str(e.get("template") or ""),
            "language": str(e.get("language") or "en"),
            "params": [p for p in e.get("params") or [] if p in PARAMS],
        }
    return out


def public_settings(s: WhatsAppSettings) -> dict[str, Any]:
    return {
        "account": str(s.account_id) if s.account_id else None,
        "account_ready": active_account(s) is not None,
        "offer_at_checkout": s.offer_at_checkout,
        "events": _events(s.events),
        "callback_url_path": RECEIVER_PATH,
        "verify_token": s.account.callback_token if s.account else "",
    }


@transaction.atomic
def update_settings(actor: Any, data: dict[str, Any]) -> WhatsAppSettings:
    s = get_settings()
    s = WhatsAppSettings.objects.select_for_update().get(pk=s.pk)
    errors: dict[str, str] = {}
    if "account" in data:
        raw = data["account"]
        if raw in (None, ""):
            s.account = None
        else:
            account = IntegrationAccount.objects.filter(
                pk=raw if _uuid(raw) else None,
                provider=driver.PROVIDER_CODE,
                seller__isnull=True,
            ).first()
            if account is None:
                errors["account"] = "Choose one of your WhatsApp accounts."
            else:
                s.account = account
    if "offer_at_checkout" in data:
        s.offer_at_checkout = bool(data["offer_at_checkout"])
    if "events" in data:
        raw_events = data["events"]
        if not isinstance(raw_events, dict):
            errors["events"] = "Send the events as an object."
        else:
            events = _events(s.events)
            for code, value in raw_events.items():
                if code not in EVENTS:
                    errors[f"events.{code}"] = "Unknown event."
                    continue
                if not isinstance(value, dict):
                    errors[f"events.{code}"] = "Send this event as an object."
                    continue
                e = dict(events[code])
                if "enabled" in value:
                    e["enabled"] = bool(value["enabled"])
                if "template" in value:
                    e["template"] = str(value["template"] or "").strip()
                if "language" in value:
                    e["language"] = str(value["language"] or "").strip()
                if "params" in value:
                    params = value["params"]
                    if not isinstance(params, list) or any(p not in PARAMS for p in params):
                        errors[f"events.{code}.params"] = "Choose values from the list."
                        continue
                    if len(params) > 10:
                        errors[f"events.{code}.params"] = "At most 10 values."
                        continue
                    e["params"] = list(params)
                if e["template"] and not _TEMPLATE.match(e["template"]):
                    errors[f"events.{code}.template"] = (
                        "Template names use lowercase letters, digits and underscores."
                    )
                if not _LANGUAGE.match(e["language"]):
                    errors[f"events.{code}.language"] = "Use a language code like en or en_US."
                if e["enabled"] and not e["template"]:
                    errors[f"events.{code}.template"] = "Choose the template for this event."
                events[code] = e
            s.events = events
    if errors:
        raise WhatsAppServiceError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "whatsapp.settings_updated",
        actor=actor,
        target=s,
        changes={"account": str(s.account_id or ""), "offer": s.offer_at_checkout},
    )
    return s


def _uuid(value: Any) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def active_account(s: WhatsAppSettings | None = None) -> IntegrationAccount | None:
    """The store's WhatsApp account when it can send now."""
    s = s or get_settings()
    account = s.account
    if account is None or not module_on():
        return None
    if account.status != IntegrationAccount.Status.ACTIVE:
        return None
    return account


def offered_at_checkout() -> bool:
    """Whether checkout and the account page offer order updates on WhatsApp."""
    if not module_on():
        return False
    s = get_settings()
    return s.offer_at_checkout and active_account(s) is not None


def templates() -> list[driver.Template]:
    account = get_settings().account
    if account is None:
        raise WhatsAppServiceError("no_account", "Choose the WhatsApp account first.", 409)
    try:
        return driver.templates(integrations.connection(account))
    except driver.WhatsAppError as exc:
        if exc.auth:
            integrations.mark_error(account, exc.detail)
        raise WhatsAppServiceError(exc.code, exc.detail, exc.status) from exc
    except http.ProviderUnreachable as exc:
        raise WhatsAppServiceError("unreachable", str(exc), 502) from exc


# ---------------------------------------------------------------------------
# Consent
# ---------------------------------------------------------------------------
def set_consent(
    phone: str, opted_in: bool, source: str, customer: Any = None
) -> WhatsAppConsent | None:
    """Record a number's choice (a newer choice replaces the older one)."""
    number = normalize_phone(phone)
    if number is None:
        return None
    now = timezone.now()
    consent, _ = WhatsAppConsent.objects.select_for_update().get_or_create(
        phone=number, defaults={"source": source, "customer": customer}
    )
    if customer is not None:
        consent.customer = customer
    if opted_in and not consent.opted_in:
        consent.opted_in_at = now
    if not opted_in and consent.opted_in:
        consent.opted_out_at = now
    consent.opted_in = opted_in
    consent.source = source
    consent.save()
    return consent


def consented(phone: str | None) -> bool:
    return bool(phone) and WhatsAppConsent.objects.filter(phone=phone, opted_in=True).exists()


def customer_choice(customer: Any) -> dict[str, Any]:
    """The account page: the customer's number and whether it gets updates."""
    consent = WhatsAppConsent.objects.filter(customer=customer).order_by("-updated_at").first()
    phone = consent.phone if consent else normalize_phone(getattr(customer, "phone", ""))
    if phone is None:
        from apps.customers.models import Address

        address = Address.objects.filter(customer=customer).first()
        phone = normalize_phone(address.phone) if address else None
    return {
        "offered": offered_at_checkout(),
        "opted_in": bool(consent and consent.opted_in),
        "phone": f"+{phone}" if phone else "",
    }


@transaction.atomic
def update_customer_choice(customer: Any, data: dict[str, Any]) -> dict[str, Any]:
    if not offered_at_checkout():
        raise WhatsAppServiceError(
            "not_offered", "This store does not send updates on WhatsApp.", 409
        )
    opted_in = bool(data.get("opted_in"))
    current = customer_choice(customer)
    raw = data.get("phone") or current["phone"]
    if normalize_phone(raw) is None:
        raise WhatsAppServiceError(
            "invalid",
            "Enter your WhatsApp number.",
            400,
            {"phone": "Enter a mobile number like 98765 43210 or +44 7700 900123."},
        )
    old = normalize_phone(current["phone"])
    new = normalize_phone(raw)
    if old and old != new:
        set_consent(old, False, WhatsAppConsent.Source.ACCOUNT, customer)
    set_consent(raw, opted_in, WhatsAppConsent.Source.ACCOUNT, customer)
    return customer_choice(customer)


# ---------------------------------------------------------------------------
# Events → queued messages
# ---------------------------------------------------------------------------
def _money(amount: Any, currency: str) -> str:
    value = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    return f"₹{value:,.2f}" if currency == "INR" else f"{currency} {value:,.2f}"


def _order_link(order: Any) -> str:
    """The customer's order page; guests get the store's address (their private order link is
    the one emailed to them, and issuing another would stop that one working)."""
    from apps.tenancy.models import TenantDomain

    domain = (
        TenantDomain.objects.filter(
            tenant_id=order.tenant_id,
            is_primary=True,
            verification_status=TenantDomain.Verification.VERIFIED,
        )
        .values_list("domain", flat=True)
        .first()
    )
    if not domain:
        return ""
    base = f"{django_settings.PUBLIC_URL_SCHEME}://{domain}"
    return f"{base}/account/orders/{order.number}" if order.customer_id else base


def _values(order: Any, names: list[str], *, shipment: Any = None, amount: Any = None) -> list[str]:
    address = order.shipping_address or {}
    tenant = current_tenant()
    known = {
        "customer_name": str(address.get("full_name") or "").strip()
        or (order.customer.first_name if order.customer_id else "")
        or "Customer",
        "order_number": order.number,
        "amount": _money(order.total if amount is None else amount, order.currency),
        "courier": (shipment.carrier if shipment else "") or "",
        "awb": (shipment.tracking_number if shipment else "") or "",
        "store_name": tenant.name if tenant else "",
    }
    if "tracking_link" in names:
        known["tracking_link"] = _order_link(order)
    return [str(known.get(n, ""))[:1000] for n in names]


def _queue(order: Any, event: str, key: str, *, shipment: Any = None, amount: Any = None) -> None:
    if not module_on():
        return
    s = get_settings()
    cfg = _events(s.events)[event]
    account = active_account(s)
    if not cfg["enabled"] or not cfg["template"] or account is None:
        return
    phone = normalize_phone(order.phone)
    if not consented(phone):
        return
    values = _values(order, cfg["params"], shipment=shipment, amount=amount)
    missing = [p for p, v in zip(cfg["params"], values, strict=True) if not v]
    try:
        with transaction.atomic():
            message = WhatsAppMessage.objects.create(
                account=account,
                order=order,
                customer_id=order.customer_id,
                phone=phone,
                event=event,
                template=cfg["template"],
                language=cfg["language"],
                params=values,
                key=key[:120],
                status=MS.FAILED if missing else MS.QUEUED,
                error=(
                    f"Nothing to send for {', '.join(PARAMS[p].lower() for p in missing)}."
                    if missing
                    else ""
                ),
            )
    except IntegrityError:
        return  # already queued for this event
    if missing:
        return
    from apps.whatsapp.tasks import send_whatsapp

    tenant_id = str(require_tenant_id())
    transaction.on_commit(
        lambda: send_whatsapp.delay(tenant_id=tenant_id, message_id=str(message.pk))
    )


def _latest_shipment(order: Any) -> Any:
    return order.shipments.exclude(status="cancelled").order_by("-created_at").first()


def on_order_event(order: Any, event: Any) -> None:
    """Called for each order timeline event (orders._event)."""
    if event.is_internal or event.to_status == event.from_status or not event.to_status:
        return
    if event.kind not in ("status", "shipment"):
        return
    to = event.to_status
    if to == "confirmed":
        _queue(order, "order_confirmed", f"order_confirmed:{order.pk}")
    elif to in ("shipped", "partially_fulfilled"):
        shipment = _latest_shipment(order)
        key = f"shipped:{shipment.pk}" if shipment else f"shipped:{order.pk}"
        _queue(order, "shipped", key, shipment=shipment)
    elif to == "out_for_delivery":
        _queue(
            order,
            "out_for_delivery",
            f"out_for_delivery:{order.pk}",
            shipment=_latest_shipment(order),
        )
    elif to == "delivered":
        _queue(order, "delivered", f"delivered:{order.pk}", shipment=_latest_shipment(order))


def on_delivery_failed(shipment: Any) -> None:
    """A courier reported a failed delivery attempt (once per attempt)."""
    stamp = timezone.now().strftime("%Y%m%d%H%M")
    _queue(
        shipment.order,
        "delivery_failed",
        f"delivery_failed:{shipment.pk}:{stamp}",
        shipment=shipment,
    )


def on_refund(order: Any, refund: Any) -> None:
    _queue(order, "refund_issued", f"refund_issued:{refund.pk}", amount=refund.amount)


# ---------------------------------------------------------------------------
# Sending (Celery)
# ---------------------------------------------------------------------------
class RetryLater(Exception):
    """The send should be tried again (rate limit, provider error, network)."""


def send(message_id: str, *, final: bool) -> str:
    """Send one queued message; returns its status. Raises RetryLater for Celery to retry,
    unless ``final`` (the last attempt), when the message is marked failed instead."""
    with transaction.atomic():
        message = WhatsAppMessage.objects.select_for_update().filter(pk=message_id).first()
        if message is None or message.status != MS.QUEUED:
            return message.status if message else "missing"
        message.attempts += 1
        message.save(update_fields=["attempts", "updated_at"])
    account = active_account()
    if account is None or account.pk != message.account_id:
        return _fail(message, "The WhatsApp account is not active any more.")
    if not consented(message.phone):
        return _fail(message, "The customer turned WhatsApp updates off.")
    try:
        provider_id = driver.send_template(
            integrations.connection(account),
            message.phone,
            message.template,
            message.language,
            list(message.params),
        )
    except driver.WhatsAppError as exc:
        if exc.auth:
            integrations.mark_error(account, exc.detail)
            return _fail(message, exc.detail)
        if exc.retry and not final:
            _note(message, exc.detail)
            raise RetryLater(exc.detail) from exc
        return _fail(message, exc.detail)
    except http.ProviderUnreachable as exc:
        if not final:
            _note(message, str(exc))
            raise RetryLater(str(exc)) from exc
        return _fail(message, str(exc))
    WhatsAppMessage.objects.filter(pk=message.pk, status=MS.QUEUED).update(
        status=MS.ACCEPTED,
        provider_message_id=provider_id[:200],
        sent_at=timezone.now(),
        error="",
        updated_at=timezone.now(),
    )
    return MS.ACCEPTED


def _note(message: WhatsAppMessage, error: str) -> None:
    WhatsAppMessage.objects.filter(pk=message.pk).update(
        error=error[:300], updated_at=timezone.now()
    )


def _fail(message: WhatsAppMessage, error: str) -> str:
    WhatsAppMessage.objects.filter(pk=message.pk).update(
        status=MS.FAILED, error=error[:300], updated_at=timezone.now()
    )
    return MS.FAILED


# ---------------------------------------------------------------------------
# Webhook (Meta → us)
# ---------------------------------------------------------------------------
def _whatsapp_accounts() -> list[tuple[IntegrationAccount, dict[str, Any]]]:
    return [
        (a, integrations.connection(a).credentials)
        for a in IntegrationAccount.objects.filter(
            provider=driver.PROVIDER_CODE, seller__isnull=True
        )
    ]


def verify_subscription(mode: str, token: str, challenge: str) -> str:
    """Meta's GET handshake: echo ``hub.challenge`` when the verify token is one of ours."""
    import hmac

    if mode != "subscribe" or not token:
        raise WhatsAppServiceError("forbidden", "Verification failed.", 403)
    if not any(
        hmac.compare_digest(a.callback_token, token)
        for a in IntegrationAccount.objects.filter(provider=driver.PROVIDER_CODE)
    ):
        raise WhatsAppServiceError("forbidden", "Verification failed.", 403)
    return challenge[:200]


def receive(body: bytes, signature: str) -> dict[str, int]:
    """Delivery receipts and inbound messages for this store's WhatsApp number(s)."""
    started = timezone.now()
    try:
        data = json.loads(body.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WhatsAppServiceError("invalid", "Not JSON.", 400) from exc
    if not isinstance(data, dict) or data.get("object") != "whatsapp_business_account":
        return {"statuses": 0, "opt_outs": 0, "ignored": 1}
    accounts = _whatsapp_accounts()
    counts = {"statuses": 0, "opt_outs": 0, "ignored": 0}
    checked: set[Any] = set()
    for entry in data.get("entry") or []:
        for change in (entry or {}).get("changes") or []:
            value = (change or {}).get("value") or {}
            phone_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            match = next(
                ((a, c) for a, c in accounts if str(c.get("phone_number_id") or "") == phone_id),
                None,
            )
            if match is None:
                counts["ignored"] += 1
                continue
            account, creds = match
            if account.pk not in checked:
                if not driver.signature_valid(str(creds.get("app_secret") or ""), body, signature):
                    _log_in(account, started, 401, "Signature did not match the app secret.")
                    raise WhatsAppServiceError("unauthorized", "Bad signature.", 401)
                checked.add(account.pk)
            for status in value.get("statuses") or []:
                counts["statuses"] += _apply_status(account, status)
            for message in value.get("messages") or []:
                counts["opt_outs"] += _apply_inbound(message)
    for account, _ in accounts:
        if account.pk in checked:
            _log_in(account, started, 200, "")
    return counts


def _apply_status(account: IntegrationAccount, status: Any) -> int:
    if not isinstance(status, dict):
        return 0
    message = WhatsAppMessage.objects.filter(
        account=account, provider_message_id=str(status.get("id") or "")
    ).first()
    if message is None or not status.get("id"):
        return 0
    new = str(status.get("status") or "")
    now = timezone.now()
    if new == "failed":
        errors = status.get("errors") or [{}]
        first = errors[0] if isinstance(errors[0], dict) else {}
        detail = str(first.get("title") or first.get("message") or "Not delivered.")
        if first.get("code"):
            detail += f" (code {first.get('code')})"
        if message.status != MS.READ:
            message.status, message.error = MS.FAILED, detail[:300]
            message.save(update_fields=["status", "error", "updated_at"])
            if message.event == "campaign":  # Phase 14: a WhatsApp campaign message
                from apps.campaigns.whatsapp_sending import on_failed_status

                try:
                    code = int(first.get("code"))
                except (TypeError, ValueError):
                    code = None
                on_failed_status(message, code)
        return 1
    target = {"sent": MS.SENT, "delivered": MS.DELIVERED, "read": MS.READ}.get(new)
    if target is None or message.status == MS.FAILED:
        return 0
    if _RANK[target] > _RANK.get(message.status, 0):
        message.status = target
    if target in (MS.DELIVERED, MS.READ) and message.delivered_at is None:
        message.delivered_at = now
    if target == MS.READ and message.read_at is None:
        message.read_at = now
    message.save(update_fields=["status", "delivered_at", "read_at", "updated_at"])
    return 1


def _apply_inbound(message: Any) -> int:
    """A customer's reply. STOP (and similar) turns their updates off."""
    if not isinstance(message, dict) or message.get("type") != "text":
        return 0
    text = str(((message.get("text") or {}).get("body")) or "").strip().upper()
    if text not in _STOP:
        return 0
    number = normalize_phone("+" + str(message.get("from") or ""))
    if number is None:
        return 0
    with transaction.atomic():
        set_consent("+" + number, False, WhatsAppConsent.Source.REPLY)
        from apps.campaigns.services import on_whatsapp_stop

        on_whatsapp_stop("+" + number)  # STOP also ends WhatsApp offers (Phase 14)
    return 1


def _log_in(account: IntegrationAccount, started: Any, status: int, error: str) -> None:
    IntegrationCall.objects.create(
        tenant_id=account.tenant_id,
        account=account,
        direction=IntegrationCall.Direction.IN,
        method="POST",
        path=RECEIVER_PATH,
        status_code=status,
        ok=status == 200,
        duration_ms=int((timezone.now() - started).total_seconds() * 1000),
        error=error[:300],
    )

"""Webhook endpoints and deliveries.

Signing: ``X-Commerce-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "<t>.<body>">`` with the
endpoint's secret. Receivers should check the signature, reject old timestamps (e.g. older than
5 minutes) and ignore an ``X-Commerce-Event-Id`` they have already processed (a resend keeps the
event id).

Retries: an attempt that gets no 2xx answer is retried after 1 min, 5 min, 30 min, 2 h, 6 h,
12 h and 24 h (8 attempts in all), then given up. After 20 failed attempts in a row an endpoint
is disabled and staff who manage webhooks are emailed; enabling it again resets the count.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta
from typing import Any

from cryptography.fernet import InvalidToken
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.webhooks import sender
from apps.webhooks.events import EVENTS, PING, queue_now
from apps.webhooks.models import WebhookDelivery, WebhookEndpoint, WebhookEvent
from core import crypto
from core.tenant_context import require_tenant_id

BACKOFF = (60, 300, 1800, 7200, 21600, 43200, 86400)
MAX_ATTEMPTS = len(BACKOFF) + 1
DISABLE_AFTER = 20
MAX_ENDPOINTS = 10
LEASE = timedelta(minutes=2)
USER_AGENT = "CommercePlatform-Webhooks/1.0"
PERMISSION = "webhooks.endpoint.manage_settings"

Status = WebhookDelivery.Status


class WebhookError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def module_enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("webhooks")


def require_enabled() -> None:
    if not module_enabled():
        raise WebhookError("not_found", "Not found.", 404)


# ---------------------------------------------------------------------------
# Secrets and signatures
# ---------------------------------------------------------------------------
def _new_secret() -> str:
    return f"whsec_{secrets.token_urlsafe(32)}"


def _encrypt(secret: str) -> str:
    return crypto.fernet("payment").encrypt(secret.encode()).decode()


def _secret(endpoint: WebhookEndpoint) -> str:
    try:
        return crypto.fernet("payment").decrypt(endpoint.secret_enc.encode()).decode()
    except InvalidToken as exc:
        raise WebhookError(
            "secret_unreadable", "The signing secret cannot be read. Rotate it.", 409
        ) from exc


def body_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()


def signature(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"t={timestamp},v1={mac.hexdigest()}"


def envelope(event: WebhookEvent) -> dict[str, Any]:
    from apps.tenancy.models import Tenant

    tenant = Tenant.objects.filter(pk=event.tenant_id).only("slug").first()
    return {
        "id": str(event.pk),
        "type": event.type,
        "created_at": event.created_at.isoformat(),
        "store": tenant.slug if tenant else "",
        "data": event.payload,
    }


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def _clean(data: dict[str, Any], current: WebhookEndpoint | None) -> dict[str, Any]:
    errors: dict[str, str] = {}
    out: dict[str, Any] = {}
    if "url" in data or current is None:
        url = str(data.get("url") or "").strip()
        if not url:
            errors["url"] = "Enter the address that should receive events."
        elif len(url) > 500:
            errors["url"] = "Use at most 500 characters."
        else:
            try:
                sender.check_url(url)
            except sender.TargetNotAllowed as exc:
                errors["url"] = str(exc)
        out["url"] = url
    if "description" in data:
        out["description"] = str(data.get("description") or "").strip()[:200]
    if "events" in data or current is None:
        raw = data.get("events")
        if not isinstance(raw, list) or not raw:
            errors["events"] = "Choose at least one event."
        else:
            unknown = [e for e in raw if e not in EVENTS]
            if unknown:
                errors["events"] = f"Unknown events: {', '.join(map(str, unknown))}."
            out["events"] = [e for e in EVENTS if e in raw]
    if "is_active" in data:
        out["is_active"] = bool(data["is_active"])
    if errors:
        raise WebhookError("invalid", "Please fix the highlighted fields.", 400, errors)
    return out


@transaction.atomic
def create_endpoint(actor: User, data: dict[str, Any]) -> tuple[WebhookEndpoint, str]:
    clean = _clean(data, None)
    if WebhookEndpoint.objects.count() >= MAX_ENDPOINTS:
        raise WebhookError("limit", f"A store can have at most {MAX_ENDPOINTS} endpoints.", 409)
    secret = _new_secret()
    endpoint = WebhookEndpoint.objects.create(
        tenant_id=require_tenant_id(),
        url=clean["url"],
        description=clean.get("description", ""),
        events=clean["events"],
        is_active=clean.get("is_active", True),
        secret_enc=_encrypt(secret),
        created_by_id=actor.pk,
    )
    audit.record(
        "webhooks.endpoint_created",
        actor=actor,
        target=endpoint,
        changes={"url": endpoint.url, "events": endpoint.events},
    )
    return endpoint, secret


@transaction.atomic
def update_endpoint(
    actor: User, endpoint: WebhookEndpoint, data: dict[str, Any]
) -> WebhookEndpoint:
    endpoint = WebhookEndpoint.objects.select_for_update().get(pk=endpoint.pk)
    clean = _clean(data, endpoint)
    for field, value in clean.items():
        setattr(endpoint, field, value)
    if clean.get("is_active"):
        endpoint.consecutive_failures, endpoint.disabled_reason, endpoint.disabled_at = 0, "", None
    endpoint.save()
    audit.record(
        "webhooks.endpoint_updated", actor=actor, target=endpoint, changes={"fields": list(clean)}
    )
    return endpoint


@transaction.atomic
def rotate_secret(actor: User, endpoint: WebhookEndpoint) -> str:
    secret = _new_secret()
    WebhookEndpoint.objects.filter(pk=endpoint.pk).update(secret_enc=_encrypt(secret))
    audit.record("webhooks.secret_rotated", actor=actor, target=endpoint, changes={})
    return secret


def delete_endpoint(actor: User, endpoint: WebhookEndpoint) -> None:
    with transaction.atomic():
        audit.record(
            "webhooks.endpoint_deleted", actor=actor, target=endpoint, changes={"url": endpoint.url}
        )
        endpoint.delete()


def get_endpoint(endpoint_id: Any) -> WebhookEndpoint:
    endpoint = WebhookEndpoint.objects.filter(pk=endpoint_id).first()
    if endpoint is None:
        raise WebhookError("not_found", "Endpoint not found.", 404)
    return endpoint


# ---------------------------------------------------------------------------
# Delivering
# ---------------------------------------------------------------------------
def _claim(delivery_id: Any) -> WebhookDelivery | None:
    """Take a due delivery for one attempt (a short lease stops a second worker taking it)."""
    now = timezone.now()
    with transaction.atomic():
        d = (
            WebhookDelivery.objects.select_for_update(skip_locked=True)
            .select_related("endpoint", "event")
            .filter(pk=delivery_id, status=Status.PENDING, next_attempt_at__lte=now)
            .first()
        )
        if d is None:
            return None
        if not d.endpoint.is_active:
            d.status, d.next_attempt_at, d.error = Status.GAVE_UP, None, "The endpoint is disabled."
            d.save(update_fields=["status", "next_attempt_at", "error", "updated_at"])
            return None
        d.attempts += 1
        d.last_attempt_at = now
        d.next_attempt_at = now + LEASE
        d.save(update_fields=["attempts", "last_attempt_at", "next_attempt_at", "updated_at"])
        return d


def _send(d: WebhookDelivery) -> tuple[int | None, str, str, int]:
    """(status, response excerpt, error, duration). Never raises."""
    payload = envelope(d.event)
    body = body_bytes(payload)
    try:
        secret = _secret(d.endpoint)
    except WebhookError as exc:
        return None, "", exc.detail, 0
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "X-Commerce-Event": d.event.type,
        "X-Commerce-Event-Id": str(d.event.pk),
        "X-Commerce-Delivery": str(d.pk),
        "X-Commerce-Signature": signature(secret, int(time.time()), body),
    }
    try:
        res = sender.post(d.endpoint.url, body, headers)
    except (sender.TargetNotAllowed, sender.DeliveryFailed) as exc:
        return None, "", str(exc)[:300], 0
    return res.status, res.excerpt, "", res.duration_ms


def attempt(delivery_id: Any) -> WebhookDelivery | None:
    d = _claim(delivery_id)
    if d is None:
        return None
    status, excerpt, error, duration = _send(d)
    ok = status is not None and 200 <= status < 300
    with transaction.atomic():
        d = WebhookDelivery.objects.select_for_update().select_related("endpoint").get(pk=d.pk)
        endpoint = WebhookEndpoint.objects.select_for_update().get(pk=d.endpoint_id)
        d.response_status, d.response_excerpt, d.duration_ms = status, excerpt[:500], duration
        if ok:
            d.status, d.next_attempt_at, d.error = Status.SUCCEEDED, None, ""
            endpoint.consecutive_failures = 0
        else:
            d.error = error or f"The endpoint answered {status}."
            if d.attempts >= MAX_ATTEMPTS:
                d.status, d.next_attempt_at = Status.GAVE_UP, None
            else:
                d.next_attempt_at = timezone.now() + timedelta(seconds=BACKOFF[d.attempts - 1])
            endpoint.consecutive_failures += 1
        d.save()
        endpoint.save(update_fields=["consecutive_failures", "updated_at"])
        if not ok and endpoint.is_active and endpoint.consecutive_failures >= DISABLE_AFTER:
            _auto_disable(endpoint)
    return d


def _auto_disable(endpoint: WebhookEndpoint) -> None:
    now = timezone.now()
    reason = f"Disabled after {endpoint.consecutive_failures} failed attempts in a row."
    endpoint.is_active, endpoint.disabled_reason, endpoint.disabled_at = False, reason, now
    endpoint.save(update_fields=["is_active", "disabled_reason", "disabled_at", "updated_at"])
    endpoint.deliveries.filter(status=Status.PENDING).update(
        status=Status.GAVE_UP,
        next_attempt_at=None,
        error="The endpoint was disabled.",
        updated_at=now,
    )
    audit.record("webhooks.endpoint_disabled", target=endpoint, changes={"reason": reason})
    tenant_id = endpoint.tenant_id
    transaction.on_commit(lambda: _email_disabled(tenant_id, endpoint.pk))


def _email_disabled(tenant_id: Any, endpoint_id: Any) -> None:
    """Runs after commit, possibly outside the store's context: it enters it itself."""
    from apps.tenancy.models import Tenant
    from core.tenant_context import rls_bypass, tenant_context

    with rls_bypass():
        tenant = Tenant.objects.filter(pk=tenant_id).first()
    if tenant is not None:
        with tenant_context(tenant):
            _email_disabled_in_store(endpoint_id)


def _email_disabled_in_store(endpoint_id: Any) -> None:
    from apps.accounts.models import PrincipalType
    from apps.notifications.mail import send_store_mail
    from apps.rbac.selectors import has_permission

    endpoint = WebhookEndpoint.objects.filter(pk=endpoint_id).first()
    if endpoint is None:
        return
    staff = [
        u.email
        for u in User.objects.filter(
            principal_type=PrincipalType.TENANT_STAFF, status=User.Status.ACTIVE
        )
        if has_permission(u, PERMISSION)
    ]
    if staff:
        send_store_mail(
            "A webhook endpoint was disabled",
            f"Events are no longer sent to {endpoint.url}.\n\n{endpoint.disabled_reason}\n\n"
            "Check the delivery log in Settings → Webhooks, fix the endpoint and enable it again.",
            staff,
        )


def send_due(limit: int = 200) -> int:
    """Attempt every due delivery of the current store (beat runs this per store)."""
    ids = list(
        WebhookDelivery.objects.filter(status=Status.PENDING, next_attempt_at__lte=timezone.now())
        .order_by("next_attempt_at")
        .values_list("pk", flat=True)[:limit]
    )
    done = 0
    for pk in ids:
        done += attempt(pk) is not None
    return done


@transaction.atomic
def resend(actor: User, delivery: WebhookDelivery) -> WebhookDelivery:
    """A new delivery of the same event (same event id) to the same endpoint."""
    if not delivery.endpoint.is_active:
        raise WebhookError("endpoint_disabled", "Enable the endpoint before resending.", 409)
    copy = WebhookDelivery.objects.create(
        tenant_id=delivery.tenant_id,
        endpoint=delivery.endpoint,
        event=delivery.event,
        next_attempt_at=timezone.now(),
    )
    audit.record("webhooks.delivery_resent", actor=actor, target=copy, changes={})
    queue_now(delivery.tenant_id, [copy.pk])
    return copy


def send_test(actor: User, endpoint: WebhookEndpoint) -> WebhookDelivery:
    """Send a ``ping`` event now and return the delivery with its result."""
    if not endpoint.is_active:
        raise WebhookError("endpoint_disabled", "Enable the endpoint before sending a test.", 409)
    with transaction.atomic():
        event = WebhookEvent.objects.create(
            tenant_id=endpoint.tenant_id,
            type=PING,
            payload={"message": "Test event from your store.", "endpoint_id": str(endpoint.pk)},
        )
        d = WebhookDelivery.objects.create(
            tenant_id=endpoint.tenant_id,
            endpoint=endpoint,
            event=event,
            next_attempt_at=timezone.now(),
        )
    audit.record("webhooks.test_sent", actor=actor, target=endpoint, changes={})
    return attempt(d.pk) or d


def deliveries(filters: dict[str, Any]) -> Any:
    qs = WebhookDelivery.objects.select_related("event", "endpoint").order_by("-created_at")
    if filters.get("endpoint"):
        qs = qs.filter(endpoint_id=filters["endpoint"])
    if filters.get("status"):
        qs = qs.filter(status=filters["status"])
    if filters.get("event"):
        qs = qs.filter(event__type=filters["event"])
    return qs


def get_delivery(delivery_id: Any) -> WebhookDelivery:
    d = WebhookDelivery.objects.select_related("event", "endpoint").filter(pk=delivery_id).first()
    if d is None:
        raise WebhookError("not_found", "Delivery not found.", 404)
    return d

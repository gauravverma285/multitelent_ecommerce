"""Push notifications through Firebase Cloud Messaging (HTTP v1).

* Devices register their FCM token after sign-in (``register_device``) and remove it on sign-out.
* Triggers (order events, seller orders, payouts) call ``notify``; the push itself is sent by a
  Celery task after the transaction commits. ``PushLog`` makes each event go out at most once
  per person, so retries and duplicate triggers are harmless.
* Without ``FCM_CREDENTIALS_FILE`` nothing is sent: the apps keep working without push.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.notifications.models import DeviceToken, NotificationPreference
from core.tenant_context import current_tenant

log = logging.getLogger(__name__)

MAX_DEVICES_PER_USER = 10
CATEGORIES = {
    DeviceToken.App.CUSTOMER: ("order_updates", "delivery", "returns"),
    DeviceToken.App.SELLER: ("seller_orders", "payouts"),
}


class PushError(Exception):
    def __init__(self, code: str, detail: str, status: int = 400, fields: dict | None = None):
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


# ---------------------------------------------------------------------------
# Devices and preferences
# ---------------------------------------------------------------------------
def register_device(user: User, app: str, platform: str, token: Any) -> DeviceToken:
    token = token.strip() if isinstance(token, str) else ""
    if not token or len(token) > 512 or any(c.isspace() for c in token):
        raise PushError("invalid", "Invalid device token.", 400, {"token": "Invalid token."})
    if platform not in DeviceToken.Platform.values:
        raise PushError("invalid", "Unknown platform.", 400, {"platform": "Android or iOS."})
    with transaction.atomic():
        # The same phone, someone else signed in: the token now belongs to them.
        device, _ = DeviceToken.objects.update_or_create(
            app=app,
            token=token,
            defaults={"user": user, "platform": platform, "last_seen_at": timezone.now()},
        )
        stale = DeviceToken.objects.filter(user=user, app=app).order_by("-last_seen_at")[
            MAX_DEVICES_PER_USER:
        ]
        DeviceToken.objects.filter(pk__in=[d.pk for d in stale]).delete()
    return device


def unregister_device(user: User, app: str, token: Any) -> None:
    if isinstance(token, str):
        DeviceToken.objects.filter(user=user, app=app, token=token.strip()).delete()


def preferences(user: User, app: str) -> dict[str, bool]:
    pref = NotificationPreference.objects.filter(user=user).first()
    return {c: getattr(pref, c) if pref else True for c in CATEGORIES[app]}


def update_preferences(user: User, app: str, data: dict[str, Any]) -> dict[str, bool]:
    allowed = CATEGORIES[app]
    unknown = set(data) - set(allowed)
    if unknown:
        raise PushError("invalid", "Unknown setting.", 400, {k: "Unknown." for k in unknown})
    changes = {k: bool(v) for k, v in data.items()}
    with transaction.atomic():
        pref, _ = NotificationPreference.objects.select_for_update().get_or_create(user=user)
        for k, v in changes.items():
            setattr(pref, k, v)
        pref.save()
    return preferences(user, app)


def wants(user_id: Any, category: str) -> bool:
    pref = NotificationPreference.objects.filter(user_id=user_id).first()
    return pref is None or bool(getattr(pref, category, True))


# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------
def notify(
    *,
    user_id: Any,
    app: str,
    category: str,
    key: str,
    body: str,
    data: dict[str, str],
    title: str = "",
) -> None:
    """Queue a push to everyone's devices for ``user_id`` once the transaction commits."""
    tenant = current_tenant()
    if tenant is None or user_id is None:
        return
    from apps.notifications.tasks import send_push

    payload = {
        "tenant_id": str(tenant.pk),
        "user_id": str(user_id),
        "app": app,
        "category": category,
        "key": key[:120],
        "title": (title or tenant.name)[:100],
        "body": body[:240],
        "data": {k: str(v) for k, v in data.items()},
    }
    transaction.on_commit(lambda: send_push.delay(**payload))


_STATUS_PUSH = {
    "confirmed": ("order_updates", "Order {n} is confirmed."),
    "cancelled": ("order_updates", "Order {n} was cancelled."),
    "partially_fulfilled": ("delivery", "Part of order {n} has shipped."),
    "shipped": ("delivery", "Order {n} has shipped."),
    "out_for_delivery": ("delivery", "Order {n} is out for delivery."),
    "delivered": ("delivery", "Order {n} was delivered."),
}


def on_order_event(order: Any, event: Any, category: str | None = None) -> None:
    """Customer push for an order timeline event (called by orders._event).

    Status changes map to fixed messages; return decisions and refunds pass ``category`` and
    use the event's own (customer-visible) message.
    """
    if event.is_internal or not order.customer_id:
        return
    if category:
        body, key = event.message, f"event:{event.pk}"
    elif event.to_status in _STATUS_PUSH and event.kind in ("status", "shipment"):
        if event.to_status == event.from_status:
            return
        category, text = _STATUS_PUSH[event.to_status]
        body = text.format(n=order.number)
        # Once per order and status; a second partial shipment is its own event.
        key = (
            f"event:{event.pk}"
            if event.to_status == "partially_fulfilled"
            else f"order:{order.pk}:{event.to_status}"
        )
    else:
        return
    notify(
        user_id=order.customer_id,
        app=DeviceToken.App.CUSTOMER,
        category=category,
        key=key,
        body=body,
        data={"type": "order", "number": order.number},
    )


def on_seller_order(seller_order: Any) -> None:
    notify(
        user_id=seller_order.seller.user_id,
        app=DeviceToken.App.SELLER,
        category="seller_orders",
        key=f"seller-order:{seller_order.pk}",
        body=f"New order {seller_order.number} to accept.",
        data={"type": "seller_order", "id": str(seller_order.pk)},
    )


def on_payout(payout: Any) -> None:
    notify(
        user_id=payout.seller.user_id,
        app=DeviceToken.App.SELLER,
        category="payouts",
        key=f"payout:{payout.pk}",
        body=f"Payout of {payout.amount} recorded (reference {payout.reference}).",
        data={"type": "payout", "id": str(payout.pk)},
    )


# ---------------------------------------------------------------------------
# FCM HTTP v1 client
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SendResult:
    ok: bool = False
    invalid_token: bool = False  # delete the token
    retry: bool = False  # temporary problem (quota, server error)


class FcmClient:
    SCOPE = "https://www.googleapis.com/auth/firebase.messaging"

    def __init__(self, credentials: dict[str, Any]) -> None:
        self.project_id = credentials["project_id"]
        self.client_email = credentials["client_email"]
        self.private_key = credentials["private_key"]
        self.token_uri = credentials.get("token_uri", "https://oauth2.googleapis.com/token")
        self._lock = threading.Lock()
        self._access: tuple[str, float] | None = None

    def _access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] > time.time() + 60:
                return self._access[0]
            now = int(time.time())
            assertion = jwt.encode(
                {
                    "iss": self.client_email,
                    "scope": self.SCOPE,
                    "aud": self.token_uri,
                    "iat": now,
                    "exp": now + 3600,
                },
                self.private_key,
                algorithm="RS256",
            )
            grant = "urn:ietf:params:oauth:grant-type:jwt-bearer"
            body = urllib.parse.urlencode({"grant_type": grant, "assertion": assertion}).encode()
            req = urllib.request.Request(self.token_uri, data=body, method="POST")  # noqa: S310
            with urllib.request.urlopen(req, timeout=10) as res:  # noqa: S310
                data = json.load(res)
            self._access = (data["access_token"], time.time() + int(data.get("expires_in", 3600)))
            return self._access[0]

    def send(self, token: str, title: str, body: str, data: dict[str, str]) -> SendResult:
        message = {
            "message": {
                "token": token,
                "notification": {"title": title, "body": body},
                "data": data,
                "android": {"priority": "high"},
            }
        }
        url = f"https://fcm.googleapis.com/v1/projects/{self.project_id}/messages:send"
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(message).encode(),
                method="POST",
                headers={
                    "Authorization": f"Bearer {self._access_token()}",
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=10):  # noqa: S310
                return SendResult(ok=True)
        except urllib.error.HTTPError as exc:
            status = ""
            with contextlib.suppress(ValueError, AttributeError):
                status = json.load(exc).get("error", {}).get("status", "")
            if exc.code == 404 or status in ("UNREGISTERED", "INVALID_ARGUMENT", "NOT_FOUND"):
                return SendResult(invalid_token=True)
            if exc.code == 429 or exc.code >= 500:
                return SendResult(retry=True)
            log.warning("fcm send failed: %s %s", exc.code, status)
            return SendResult()
        except (urllib.error.URLError, TimeoutError, OSError):
            return SendResult(retry=True)


@lru_cache(maxsize=1)
def _client_for(path: str) -> FcmClient | None:
    try:
        with open(path, encoding="utf-8") as f:
            return FcmClient(json.load(f))
    except (OSError, ValueError, KeyError):
        log.exception("FCM credentials could not be read: pushes are disabled")
        return None


def get_client() -> FcmClient | None:
    """The FCM client, or None when push is not configured (tests replace this)."""
    path = settings.FCM_CREDENTIALS_FILE
    return _client_for(path) if path else None

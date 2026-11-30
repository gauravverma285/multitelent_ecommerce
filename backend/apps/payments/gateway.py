"""Payment gateway drivers.

``RazorpayGateway`` talks to Razorpay's REST API over HTTPS (basic auth, timeouts). The shopper
pays on Razorpay's hosted Checkout, so card data never reaches our servers.

``SimulatedGateway`` exists for development and CI (``PAYMENTS_SIMULATOR=true``; production
settings refuse it). It signs payments with the store's own test secret so the *same*
verification code path runs as with real Razorpay.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from django.conf import settings

RAZORPAY_API = "https://api.razorpay.com/v1"


class GatewayError(Exception):
    pass


@dataclass(frozen=True)
class GatewayOrder:
    id: str
    amount: int  # minor units (paise)
    currency: str


class Gateway(Protocol):
    simulated: bool

    def create_order(
        self, *, amount: int, currency: str, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder: ...

    def refund(self, *, payment_id: str, amount: int, notes: dict[str, str]) -> str: ...


def signature(secret: str, message: str) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def verify_checkout_signature(secret: str, order_id: str, payment_id: str, sig: str) -> bool:
    """Razorpay Checkout callback: HMAC-SHA256(order_id|payment_id, key_secret)."""
    if not (secret and order_id and payment_id and sig):
        return False
    return hmac.compare_digest(signature(secret, f"{order_id}|{payment_id}"), sig)


def verify_webhook_signature(secret: str, raw_body: bytes, sig: str) -> bool:
    """Razorpay webhooks: HMAC-SHA256(raw request body, webhook_secret)."""
    if not (secret and sig):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


class RazorpayGateway:
    simulated = False

    def __init__(self, key_id: str, key_secret: str, timeout: float = 10.0) -> None:
        self._auth = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
        self._timeout = timeout

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        # Fixed https:// Razorpay endpoint; never a caller-supplied URL.
        req = urllib.request.Request(  # noqa: S310
            f"{RAZORPAY_API}{path}",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Basic {self._auth}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as res:  # noqa: S310 (fixed https URL)
                return json.loads(res.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            raise GatewayError(f"Razorpay returned {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise GatewayError(f"Razorpay is unreachable: {exc}") from exc

    def create_order(
        self, *, amount: int, currency: str, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder:
        data = self._post(
            "/orders", {"amount": amount, "currency": currency, "receipt": receipt, "notes": notes}
        )
        if data.get("amount") != amount or data.get("currency") != currency:
            raise GatewayError("Razorpay order does not match the requested amount.")
        return GatewayOrder(id=str(data["id"]), amount=amount, currency=currency)

    def refund(self, *, payment_id: str, amount: int, notes: dict[str, str]) -> str:
        data = self._post(f"/payments/{payment_id}/refund", {"amount": amount, "notes": notes})
        return str(data["id"])


class SimulatedGateway:
    """Development / CI only. Never available in production (see settings)."""

    simulated = True

    def create_order(
        self, *, amount: int, currency: str, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder:
        return GatewayOrder(
            id=f"order_sim_{secrets.token_hex(7)}", amount=amount, currency=currency
        )

    def refund(self, *, payment_id: str, amount: int, notes: dict[str, str]) -> str:
        return f"rfnd_sim_{secrets.token_hex(7)}"


def simulator_enabled() -> bool:
    return bool(getattr(settings, "PAYMENTS_SIMULATOR", False))

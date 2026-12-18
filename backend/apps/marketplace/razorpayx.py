"""RazorpayX Payouts driver, built to Razorpay's published API documentation (razorpay.com/docs/
api/x, read 2026-12-18). Not yet verified with live keys.

The store connects its own RazorpayX account: the API key id and secret (HTTP Basic auth), the
RazorpayX account number money is paid from, and the webhook secret (Razorpay signs each webhook
with it). Calls go to ``https://api.razorpay.com/v1``:

- ``GET  /payouts?account_number=<n>&count=1`` (the connection test: a free read that also checks
  the account number);
- ``POST /contacts`` and ``POST /fund_accounts`` (``bank_account`` or ``vpa``), once per seller
  and set of payout details;
- ``POST /payouts`` with the ``X-Payout-Idempotency`` header (mandatory since 2025-03-15). A
  retry sends the same key and the same body, so RazorpayX answers with the first result instead
  of paying twice;
- ``GET  /payouts/<id>`` to poll;
- webhooks ``payout.*``: ``X-Razorpay-Signature`` is the hex HMAC-SHA256 of the raw body with the
  webhook secret.

Not verified against the docs: ``mode: "UPI"`` for payouts to a VPA fund account. The create
payout page lists NEFT, RTGS and IMPS only; Razorpay's own webhook sample shows a UPI payout.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Any

from apps.integrations import registry
from apps.integrations.registry import FieldDef, ProviderDef
from apps.integrations.services import Connection, IntegrationError

BASE = "https://api.razorpay.com/v1"
PROVIDER_CODE = "razorpayx"

_ACCOUNT_NUMBER = re.compile(r"^[0-9]{6,25}$")
# Contact and bank-account names: letters, digits, space and \u2019 - _ / ( ) . only.
_NAME_BAD = re.compile(r"[^a-zA-Z0-9 \u2019\-_/().]")
_NARRATION_BAD = re.compile(r"[^a-zA-Z0-9 ]")


class PayoutProviderError(IntegrationError):
    def __init__(
        self, code: str, detail: str, status: int = 502, *, retry: bool = False, auth: bool = False
    ) -> None:
        super().__init__(code, detail, status)
        self.retry = retry
        self.auth = auth


def _headers(conn: Connection, extra: dict[str, str] | None = None) -> dict[str, str]:
    key_id = str(conn.credentials.get("key_id") or "").strip()
    secret = str(conn.credentials.get("key_secret") or "").strip()
    if not key_id or not secret:
        raise PayoutProviderError("setup", "Enter the RazorpayX key id and key secret.", 422)
    token = base64.b64encode(f"{key_id}:{secret}".encode()).decode()
    return {"Authorization": f"Basic {token}", **(extra or {})}


def account_number(conn: Connection) -> str:
    value = re.sub(r"\s", "", str(conn.settings.get("account_number") or ""))
    if not _ACCOUNT_NUMBER.match(value):
        raise PayoutProviderError(
            "setup",
            "Enter the RazorpayX account number (digits) shown on the RazorpayX dashboard.",
            422,
        )
    return value


def _error(res: Any, what: str) -> PayoutProviderError:
    """``{"error": {"code", "description", "source", "step", "reason", "field"}}``."""
    data = res.json()
    err = data.get("error") if isinstance(data, dict) else None
    err = err if isinstance(err, dict) else {}
    description = str(err.get("description") or "").strip()
    field = str(err.get("field") or "").strip()
    retry = res.status >= 500 or res.status == 429
    auth = res.status == 401
    if auth:
        detail = "RazorpayX refused the API keys. Enter a valid key id and secret and test again."
    elif retry:
        detail = "RazorpayX is not available right now; it will be tried again."
    else:
        detail = f"RazorpayX could not {what}" + (f": {description}" if description else ".")
        if field:
            detail += f" (field {field})"
    return PayoutProviderError("provider", detail[:300], 502, retry=retry, auth=auth)


def _call(
    conn: Connection,
    method: str,
    path: str,
    what: str,
    *,
    json: Any = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    res = conn.request(method, f"{BASE}{path}", json=json, headers=_headers(conn, headers))
    if not res.ok:
        raise _error(res, what)
    data = res.json()
    return data if isinstance(data, dict) else {}


def check(conn: Connection) -> str:
    number = account_number(conn)
    if not str(conn.credentials.get("webhook_secret") or "").strip():
        raise PayoutProviderError(
            "setup", "Enter the webhook secret (used to check RazorpayX's webhooks).", 422
        )
    _call(conn, "GET", f"/payouts?account_number={number}&count=1", "read payouts")
    return f"Keys accepted. Payouts are paid from account •••• {number[-4:]}."


def clean_name(value: str, *, max_length: int, fallback: str) -> str:
    """A name RazorpayX accepts: allowed characters only, not ending in a special character
    (except "."), at least 3 characters."""
    out = re.sub(r"\s+", " ", _NAME_BAD.sub(" ", value or "")).strip()[:max_length]
    out = re.sub(r"[\u2019\-_/()]+$", "", out).strip()
    return out if len(out) >= 3 else fallback[:max_length]


def narration(value: str) -> str:
    """At most 30 letters, digits and spaces (banks may cut it after 9)."""
    out = re.sub(r"\s+", " ", _NARRATION_BAD.sub(" ", value or "")).strip()[:30].strip()
    return out or "Seller payout"


def create_contact(conn: Connection, *, name: str, email: str, phone: str, ref: str) -> str:
    body: dict[str, Any] = {"name": name, "type": "vendor", "reference_id": ref[:40]}
    if email:
        body["email"] = email
    digits = re.sub(r"\D", "", phone or "")[-10:]
    if len(digits) == 10:
        body["contact"] = digits
    data = _call(conn, "POST", "/contacts", "create the seller as a contact", json=body)
    contact_id = str(data.get("id") or "")
    if not contact_id:
        raise PayoutProviderError("provider", "RazorpayX did not return a contact id.")
    return contact_id


def create_fund_account(conn: Connection, contact_id: str, details: dict[str, str]) -> str:
    """``details``: ``{"method": "bank", "name", "ifsc", "account_number"}`` or
    ``{"method": "upi", "upi_id"}``."""
    if details["method"] == "upi":
        body: dict[str, Any] = {
            "contact_id": contact_id,
            "account_type": "vpa",
            "vpa": {"address": details["upi_id"]},
        }
    else:
        body = {
            "contact_id": contact_id,
            "account_type": "bank_account",
            "bank_account": {
                "name": details["name"],
                "ifsc": details["ifsc"],
                "account_number": details["account_number"],
            },
        }
    data = _call(conn, "POST", "/fund_accounts", "add the seller's payout details", json=body)
    fund_id = str(data.get("id") or "")
    if not fund_id:
        raise PayoutProviderError("provider", "RazorpayX did not return a fund account id.")
    return fund_id


def payout_body(
    conn: Connection,
    *,
    fund_account_id: str,
    amount_paise: int,
    mode: str,
    reference_id: str,
    text: str,
) -> dict[str, Any]:
    return {
        "account_number": account_number(conn),
        "fund_account_id": fund_account_id,
        "amount": amount_paise,
        "currency": "INR",
        "mode": mode,
        "purpose": "payout",
        "queue_if_low_balance": True,
        "reference_id": reference_id[:40],
        "narration": narration(text),
    }


def create_payout(conn: Connection, body: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
    return _call(
        conn,
        "POST",
        "/payouts",
        "create the payout",
        json=body,
        headers={"X-Payout-Idempotency": idempotency_key},
    )


def fetch_payout(conn: Connection, payout_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"pout_[A-Za-z0-9]{6,30}", payout_id):
        raise PayoutProviderError("invalid", "Not a RazorpayX payout id.", 422)
    return _call(conn, "GET", f"/payouts/{payout_id}", "read the payout")


def signature_valid(secret: str, body: bytes, header: str) -> bool:
    if not secret or not header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


PROVIDER = registry.register(
    ProviderDef(
        code=PROVIDER_CODE,
        name="RazorpayX Payouts",
        kind="payouts",
        description=(
            "Pay sellers' balances straight to their bank account or UPI id from your "
            "RazorpayX account, after staff approve each payout. RazorpayX charges its own fees."
        ),
        docs_url="https://razorpay.com/docs/api/x/payouts/",
        check=check,
        credentials=(
            FieldDef(
                "key_id",
                "Key id",
                help="RazorpayX dashboard → Account & Settings → API Keys.",
                max_length=60,
            ),
            FieldDef("key_secret", "Key secret", secret=True, max_length=200),
            FieldDef(
                "webhook_secret",
                "Webhook secret",
                secret=True,
                help="The secret you set on the webhook in RazorpayX (see the notes below).",
                max_length=200,
            ),
        ),
        settings=(
            FieldDef(
                "account_number",
                "RazorpayX account number",
                help="The account payouts are paid from (RazorpayX dashboard → My Account). "
                "Not a seller's bank account.",
                max_length=30,
            ),
        ),
        module="multivendor",
        setup_notes=(
            "RazorpayX accepts API calls only from allow-listed server IPs: add this "
            "platform's server IP under Account & Settings → Developer controls.",
            "Add a webhook in RazorpayX → Account & Settings → Webhooks with the URL shown in "
            "Marketplace → Payouts, a secret of your choice (enter it here), and the events "
            "payout.processed, payout.reversed, payout.failed, payout.rejected and "
            "payout.updated.",
            "Payouts are sent only after staff approve them. Keep enough balance in RazorpayX: "
            "a payout waits (queued) when the balance is low.",
        ),
    )
)

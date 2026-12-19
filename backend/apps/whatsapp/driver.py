"""WhatsApp Cloud API driver, built to Meta's published documentation (developers.facebook.com,
read 2026-12-18). Not yet verified with live keys.

The store connects its own WhatsApp Business account: the phone number ID and the WhatsApp
Business Account (WABA) ID from WhatsApp Manager / the app dashboard, a permanent access token of
a system user, and the app secret (Meta signs webhooks with it). Calls go to the pinned Graph API
version:

- ``GET  /<version>/<phone-number-id>?fields=display_phone_number,verified_name,quality_rating``
  (the connection test);
- ``POST /<version>/<phone-number-id>/messages`` with a ``template`` message (business-initiated
  messages must use templates Meta approved);
- ``GET  /<version>/<waba-id>/message_templates?fields=name,language,status,category,components``
  to pick templates from;
- webhooks: the ``hub.challenge`` handshake and ``X-Hub-Signature-256`` (``sha256=`` + HMAC-SHA256
  of the raw body with the app secret) on each POST.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass
from typing import Any

from apps.integrations import registry
from apps.integrations.registry import FieldDef, ProviderDef
from apps.integrations.services import Connection, IntegrationError

GRAPH = "https://graph.facebook.com"
VERSION = "v27.0"  # Graph API, introduced 2026-11-04 (changelog read 2026-12-18)
PROVIDER_CODE = "whatsapp_cloud"

#: Error codes worth retrying later: app / account rate limits, throughput, pair rate limit.
RETRY_CODES = frozenset({4, 80007, 130429, 131056})
#: The token is no longer valid (Graph API ``OAuthException`` 190); staff must fix the keys.
AUTH_CODES = frozenset({190})
#: Limits on the whole account (not one recipient): stop sending for now, try later.
ACCOUNT_LIMIT_CODES = frozenset({4, 80007, 130429})
#: Marketing messages (error codes page, read 2026-12-19). 131049: not delivered "to maintain
#: healthy ecosystem engagement" (Meta's per-person limit; wait at least 24 hours, so it is not
#: retried). 131050: the person stopped this business's marketing messages ("Do not retry").
META_LIMIT_CODE = 131049
MARKETING_OPT_OUT_CODE = 131050

_ID = re.compile(r"^[0-9]{5,25}$")
_PLACEHOLDER = re.compile(r"\{\{\s*([0-9]+)\s*\}\}")


class WhatsAppError(IntegrationError):
    def __init__(
        self,
        code: str,
        detail: str,
        status: int = 502,
        *,
        retry: bool = False,
        auth: bool = False,
        meta_code: int | None = None,
    ) -> None:
        super().__init__(code, detail, status)
        self.retry = retry
        self.auth = auth
        #: Meta's numeric error code, when it gave one.
        self.meta_code = meta_code


@dataclass(frozen=True, slots=True)
class Template:
    name: str
    language: str
    category: str
    body: str
    #: How many ``{{n}}`` placeholders the body has (each must get a value).
    params: int


def _phone_id(conn: Connection) -> str:
    value = str(conn.credentials.get("phone_number_id") or "").strip()
    if not _ID.match(value):
        raise WhatsAppError(
            "setup", "Enter the phone number ID (digits) from WhatsApp Manager.", 422
        )
    return value


def _waba_id(conn: Connection) -> str:
    value = str(conn.credentials.get("waba_id") or "").strip()
    if not _ID.match(value):
        raise WhatsAppError(
            "setup", "Enter the WhatsApp Business Account ID (digits) from WhatsApp Manager.", 422
        )
    return value


def _headers(conn: Connection) -> dict[str, str]:
    token = str(conn.credentials.get("access_token") or "").strip()
    if not token:
        raise WhatsAppError("setup", "Enter the access token.", 422)
    return {"Authorization": f"Bearer {token}"}


def _error(res: Any, what: str) -> WhatsAppError:
    """Graph API errors: ``{"error": {"message", "type", "code", "error_subcode", ...}}``."""
    data = res.json()
    err = data.get("error") if isinstance(data, dict) else None
    err = err if isinstance(err, dict) else {}
    code = err.get("code")
    message = str(err.get("error_user_msg") or err.get("message") or "").strip()
    try:
        code = int(code)
    except (TypeError, ValueError):
        code = None
    retry = res.status >= 500 or res.status == 429 or code in RETRY_CODES
    auth = res.status == 401 or code in AUTH_CODES
    if auth:
        detail = "WhatsApp refused the access token. Enter a valid permanent token and test again."
    elif retry and res.status < 500:
        detail = "WhatsApp is limiting messages right now; it will be tried again."
    else:
        detail = f"WhatsApp could not {what}" + (f": {message}" if message else ".")
        if code is not None:
            detail += f" (code {code})"
    return WhatsAppError("provider", detail[:300], 502, retry=retry, auth=auth, meta_code=code)


def _get(conn: Connection, path: str, what: str, query: str = "") -> dict[str, Any]:
    res = conn.request("GET", f"{GRAPH}/{VERSION}/{path}{query}", headers=_headers(conn))
    if not res.ok:
        raise _error(res, what)
    data = res.json()
    return data if isinstance(data, dict) else {}


def check(conn: Connection) -> str:
    """A free read: the phone number's display number and verified name."""
    _waba_id(conn)
    if not str(conn.credentials.get("app_secret") or "").strip():
        raise WhatsAppError("setup", "Enter the app secret (used to check Meta's webhooks).", 422)
    data = _get(
        conn,
        _phone_id(conn),
        "read this phone number",
        "?fields=display_phone_number,verified_name,quality_rating",
    )
    number = data.get("display_phone_number") or "the number"
    name = data.get("verified_name") or "no verified name yet"
    quality = data.get("quality_rating")
    return f"Connected to {number} ({name})" + (f", quality {quality}." if quality else ".")


def templates(conn: Connection) -> list[Template]:
    """The account's approved templates (first 200)."""
    data = _get(
        conn,
        f"{_waba_id(conn)}/message_templates",
        "list the message templates",
        "?fields=name,language,status,category,components&limit=200",
    )
    out: list[Template] = []
    for row in data.get("data") or []:
        if not isinstance(row, dict) or row.get("status") != "APPROVED":
            continue
        body = next(
            (
                str(c.get("text") or "")
                for c in row.get("components") or []
                if isinstance(c, dict) and c.get("type") == "BODY"
            ),
            "",
        )
        out.append(
            Template(
                name=str(row.get("name") or ""),
                language=str(row.get("language") or ""),
                category=str(row.get("category") or ""),
                body=body,
                params=len(set(_PLACEHOLDER.findall(body))),
            )
        )
    return sorted(out, key=lambda t: (t.name, t.language))


def template_payload(phone: str, template: str, language: str, values: list[str]) -> dict:
    """A template message with positional body parameters (``{{1}}``, ``{{2}}``...)."""
    body: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": f"+{phone}",
        "type": "template",
        "template": {"name": template, "language": {"code": language}},
    }
    if values:
        body["template"]["components"] = [
            {"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}
        ]
    return body


def send_template(
    conn: Connection, phone: str, template: str, language: str, values: list[str]
) -> str:
    """Send; returns WhatsApp's message id (``wamid...``). Acceptance only: delivery comes later
    through the webhook."""
    res = conn.request(
        "POST",
        f"{GRAPH}/{VERSION}/{_phone_id(conn)}/messages",
        json=template_payload(phone, template, language, values),
        headers=_headers(conn),
    )
    if not res.ok:
        raise _error(res, "send the message")
    data = res.json()
    messages = data.get("messages") if isinstance(data, dict) else None
    first = messages[0] if isinstance(messages, list) and messages else None
    message_id = first.get("id") if isinstance(first, dict) else None
    if not message_id:
        raise WhatsAppError("provider", "WhatsApp accepted the message but gave no id.", 502)
    return str(message_id)


def signature_valid(app_secret: str, body: bytes, header: str) -> bool:
    """``X-Hub-Signature-256: sha256=<hex HMAC-SHA256 of the raw body with the app secret>``."""
    if not app_secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256=") :].strip().lower())


PROVIDER = registry.register(
    ProviderDef(
        code=PROVIDER_CODE,
        name="WhatsApp (Meta Cloud API)",
        kind="messaging",
        description=(
            "Send order updates to customers who opted in, from your own WhatsApp Business "
            "number, with message templates Meta approved. Meta bills your account per message."
        ),
        docs_url="https://developers.facebook.com/docs/whatsapp/cloud-api",
        check=check,
        credentials=(
            FieldDef(
                "phone_number_id",
                "Phone number ID",
                help="WhatsApp Manager → Phone numbers, or the app's WhatsApp → API Setup page.",
                max_length=25,
            ),
            FieldDef(
                "waba_id",
                "WhatsApp Business Account ID",
                help="Shown next to the phone number ID on the API Setup page.",
                max_length=25,
            ),
            FieldDef(
                "access_token",
                "Permanent access token",
                secret=True,
                help="A system user token (Business Settings → System users) with "
                "whatsapp_business_messaging and whatsapp_business_management.",
                max_length=1000,
            ),
            FieldDef(
                "app_secret",
                "App secret",
                secret=True,
                help="App dashboard → App settings → Basic. Used to check that webhooks come "
                "from Meta.",
                max_length=200,
            ),
        ),
        module="whatsapp",
        setup_notes=(
            "Create the message templates in WhatsApp Manager first; only templates Meta "
            "approved can be sent to customers who have not written to you in the last 24 hours.",
            "In the app dashboard → WhatsApp → Configuration, set the callback URL and verify "
            "token shown in WhatsApp settings below, and subscribe to the 'messages' field: it "
            "brings delivery and read receipts and customers' STOP replies.",
            "Messages go only to customers who ticked 'order updates on WhatsApp' at checkout or "
            "in their account. A reply of STOP turns them off.",
        ),
    )
)

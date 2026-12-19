"""Outgoing email.

* ``send_store_mail``: email on behalf of the current store (account emails, digests, reminders).
  If the store has set up its own SMTP server it is used; otherwise, or if that server fails, the
  platform sender (``EMAIL_URL``) sends it with the store's name as the display name.
* ``send_platform_mail``: platform emails (console staff), always the platform sender.

Store SMTP servers are entered by tenants, so they are treated as untrusted: the host must be a
public DNS name that resolves only to public addresses, only mail ports are allowed, TLS is
required with certificate checks, and the connection is pinned to the address that was checked
(no DNS rebinding to an internal service between the check and the connect).
"""

from __future__ import annotations

import ipaddress
import logging
import re
import smtplib
import socket
import ssl
from dataclasses import dataclass
from email.utils import formataddr, parseaddr
from typing import Any

from cryptography.fernet import InvalidToken, MultiFernet
from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMessage, get_connection
from django.core.mail.backends.base import BaseEmailBackend
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.notifications.models import StoreEmailSettings
from core import crypto
from core.tenant_context import current_tenant, require_tenant_id

log = logging.getLogger(__name__)

ALLOWED_PORTS = (25, 465, 587, 2525)
TIMEOUT_SECONDS = 15
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")
TEST_LIMIT = 5  # test emails per store per 10 minutes


class EmailSettingsError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


# --- secrets -------------------------------------------------------------------------------


def _fernet() -> MultiFernet:
    return crypto.fernet("email")


def _encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def _decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode() if token else ""
    except InvalidToken as exc:
        raise EmailSettingsError(
            "secret_unreadable", "The saved SMTP password cannot be read. Enter it again.", 409
        ) from exc


# --- host safety ---------------------------------------------------------------------------


def _public_address(host: str, port: int) -> str:
    """Resolve ``host`` and return one address, refusing anything that is not public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise EmailSettingsError("host_not_found", "That mail server could not be found.") from exc
    addresses = {str(info[4][0]) for info in infos}
    if not addresses:
        raise EmailSettingsError("host_not_found", "That mail server could not be found.")
    if not settings.STORE_SMTP_ALLOW_PRIVATE_HOSTS:
        for a in addresses:
            if not ipaddress.ip_address(a.split("%")[0]).is_global:
                raise EmailSettingsError(
                    "host_not_allowed", "Use your email provider's public mail server."
                )
    return sorted(addresses)[0]


class _PinnedSMTP(smtplib.SMTP):
    """STARTTLS client that connects to an already-checked address; TLS still verifies the
    certificate against the original host name."""

    def __init__(self, address: str, **kwargs: Any) -> None:
        self._address = address
        super().__init__(**kwargs)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:  # type: ignore[override]
        return socket.create_connection((self._address, port), timeout, self.source_address)

    def connect(self, host: str = "localhost", port: int = 0, source_address: Any = None) -> Any:
        self._host = host  # STARTTLS verifies the certificate against this name
        return super().connect(host, port, source_address)


class _PinnedSMTPSSL(smtplib.SMTP_SSL):
    def __init__(self, address: str, **kwargs: Any) -> None:
        self._address = address
        super().__init__(**kwargs)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:  # type: ignore[override]
        sock = socket.create_connection((self._address, port), timeout, self.source_address)
        return self.context.wrap_socket(sock, server_hostname=host)

    def connect(self, host: str = "localhost", port: int = 0, source_address: Any = None) -> Any:
        self._host = host
        return super().connect(host, port, source_address)


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    security: str
    username: str
    password: str


class StoreSMTPBackend(BaseEmailBackend):
    def __init__(self, config: SmtpConfig) -> None:
        super().__init__(fail_silently=False)
        self.config = config

    def send_messages(self, email_messages: Any) -> int:
        conn = self._connect()
        sent = 0
        try:
            for m in email_messages:
                conn.sendmail(m.from_email, m.recipients(), m.message().as_bytes(linesep="\r\n"))
                sent += 1
        finally:
            self._close(conn)
        return sent

    def send_each(self, email_messages: list[Any]) -> list[BaseException | None]:
        """Send over one connection; one result per message (None = accepted). A refused
        recipient fails only its own message. Connection errors are raised."""
        conn = self._connect()
        results: list[BaseException | None] = []
        try:
            for m in email_messages:
                try:
                    conn.sendmail(
                        m.from_email, m.recipients(), m.message().as_bytes(linesep="\r\n")
                    )
                    results.append(None)
                except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError) as exc:
                    results.append(exc)
        finally:
            self._close(conn)
        return results

    @staticmethod
    def _close(conn: smtplib.SMTP) -> None:
        try:
            conn.quit()
        except (smtplib.SMTPException, OSError):
            conn.close()

    def _connect(self) -> smtplib.SMTP:
        c = self.config
        address = _public_address(c.host, c.port)
        context = ssl.create_default_context()
        conn: smtplib.SMTP
        if c.security == StoreEmailSettings.Security.SSL:
            conn = _PinnedSMTPSSL(address, context=context, timeout=TIMEOUT_SECONDS)
            conn.connect(c.host, c.port)
        else:
            conn = _PinnedSMTP(address, timeout=TIMEOUT_SECONDS)
            conn.connect(c.host, c.port)
            conn.ehlo()
            if not conn.has_extn("starttls"):
                conn.close()
                raise EmailSettingsError(
                    "no_tls", "The server does not offer STARTTLS. Try SSL/TLS on port 465."
                )
            conn.starttls(context=context)
            conn.ehlo()
        if c.username:
            try:
                conn.login(c.username, c.password)
            except BaseException:
                self._close(conn)
                raise
        return conn


def friendly_error(exc: BaseException) -> str:
    if isinstance(exc, EmailSettingsError):
        return exc.detail
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "The mail server rejected the username or password."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return "The mail server refused the sender address. Use the address of this account."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(exc, ssl.SSLError | ssl.CertificateError):
        return "A secure connection could not be made. Check the security setting and port."
    if isinstance(exc, TimeoutError | socket.timeout):
        return "The mail server did not answer in time. Check the host and port."
    if isinstance(exc, ConnectionError | OSError):
        return "Could not connect to the mail server. Check the host and port."
    return "Sending failed."


# --- settings ------------------------------------------------------------------------------


def settings_for_tenant() -> StoreEmailSettings:
    obj = StoreEmailSettings.objects.first()
    if obj is None:
        StoreEmailSettings.objects.bulk_create(
            [StoreEmailSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = StoreEmailSettings.objects.get()
    return obj


def platform_from_address() -> str:
    return parseaddr(settings.DEFAULT_FROM_EMAIL)[1] or settings.DEFAULT_FROM_EMAIL


def public_settings(s: StoreEmailSettings) -> dict[str, Any]:
    """What the admin API may show: never the password, only whether one is saved."""
    return {
        "enabled": s.enabled,
        "host": s.host,
        "port": s.port,
        "security": s.security,
        "username": s.username,
        "password_set": bool(s.password_enc),
        "from_email": s.from_email,
        "from_name": s.from_name,
        "reply_to": s.reply_to,
        "last_tested_at": s.last_tested_at,
        "last_test_ok": s.last_test_ok,
        "last_error": s.last_error,
        "last_error_at": s.last_error_at,
        "platform_sender": platform_from_address(),
    }


def _clean_name(value: str) -> str:
    return " ".join(str(value).replace("\r", " ").replace("\n", " ").split())[:100]


@transaction.atomic
def update_settings(actor: Any, data: dict[str, Any]) -> StoreEmailSettings:
    s = settings_for_tenant()
    errors: dict[str, str] = {}
    changed: list[str] = []
    if "host" in data:
        host = str(data["host"] or "").strip().lower().rstrip(".")
        if host and not HOST_RE.match(host):
            errors["host"] = "Enter the mail server's host name, for example smtp.gmail.com."
        s.host = host
        changed.append("host")
    if "port" in data:
        try:
            port = int(data["port"])
        except (TypeError, ValueError):
            port = 0
        if port not in ALLOWED_PORTS:
            errors["port"] = "Use a mail port: 587, 465, 2525 or 25."
        s.port = port or s.port
        changed.append("port")
    if "security" in data:
        if data["security"] not in StoreEmailSettings.Security.values:
            errors["security"] = "Choose STARTTLS or SSL/TLS."
        else:
            s.security = data["security"]
        changed.append("security")
    if "username" in data:
        s.username = str(data["username"] or "").strip()[:254]
        changed.append("username")
    if data.get("password") is not None:
        password = str(data["password"])
        if password and len(password) > 256:
            errors["password"] = "That password is too long."  # noqa: S105
        s.password_enc = _encrypt(password) if password else ""
        changed.append("password")
    for field in ("from_email", "reply_to"):
        if field in data:
            value = str(data[field] or "").strip()
            if value:
                try:
                    validate_email(value)
                except Exception:
                    errors[field] = "Enter a valid email address."
            setattr(s, field, value)
            changed.append(field)
    if "from_name" in data:
        s.from_name = _clean_name(data["from_name"] or "")
        changed.append("from_name")
    if "enabled" in data:
        s.enabled = bool(data["enabled"])
        changed.append("enabled")
    if s.enabled:
        if not s.host:
            errors.setdefault("host", "Enter the mail server first.")
        if not s.from_email and "@" not in s.username:
            errors.setdefault("from_email", "Enter the address emails are sent from.")
    if "host" not in errors and s.host and ("host" in changed or "port" in changed):
        try:
            _public_address(s.host, s.port)
        except EmailSettingsError as exc:
            errors["host"] = exc.detail
    if errors:
        raise EmailSettingsError("invalid", "Please fix the highlighted fields.", 400, errors)
    if {"host", "port", "security", "username", "password"} & set(changed):
        s.last_test_ok, s.last_error, s.last_error_at = None, "", None
    s.save()
    # The password is never written to the audit log, only which fields changed.
    audit.record(
        "notifications.email_settings_updated", actor=actor, target=s, changes={"fields": changed}
    )
    return s


def _config(s: StoreEmailSettings) -> SmtpConfig:
    return SmtpConfig(
        host=s.host,
        port=s.port,
        security=s.security,
        username=s.username,
        password=_decrypt(s.password_enc),
    )


def _store_message(
    s: StoreEmailSettings, store_name: str, subject: str, body: str, to: list[str]
) -> EmailMessage:
    sender = s.from_email or s.username
    return EmailMessage(
        subject=subject,
        body=body,
        from_email=formataddr((_clean_name(s.from_name or store_name), sender)),
        to=to,
        reply_to=[s.reply_to] if s.reply_to else None,
    )


def send_test_email(actor: Any) -> StoreEmailSettings:
    """Send a test through the store's own server (no fallback) and record the result."""
    s = settings_for_tenant()
    if not s.host:
        raise EmailSettingsError("not_configured", "Save the mail server settings first.")
    key = f"store-email-test:{s.tenant_id}"
    cache.add(key, 0, timeout=600)
    if cache.incr(key) > TEST_LIMIT:
        raise EmailSettingsError(
            "rate_limited", "Too many test emails. Try again in a few minutes.", 429
        )
    tenant = current_tenant()
    name = tenant.name if tenant else "Store"
    msg = _store_message(
        s,
        name,
        f"Test email from {name}",
        f"Hello,\n\nThis is a test email from {name}. Your store's email settings work.\n",
        [actor.email],
    )
    now = timezone.now()
    try:
        StoreSMTPBackend(_config(s)).send_messages([msg])
    except Exception as exc:
        s.last_tested_at, s.last_test_ok = now, False
        s.last_error, s.last_error_at = friendly_error(exc), now
        s.save(
            update_fields=[
                "last_tested_at",
                "last_test_ok",
                "last_error",
                "last_error_at",
                "updated_at",
            ]
        )
        raise EmailSettingsError("send_failed", s.last_error, 400) from exc
    s.last_tested_at, s.last_test_ok, s.last_error = now, True, ""
    s.save(update_fields=["last_tested_at", "last_test_ok", "last_error", "updated_at"])
    audit.record("notifications.email_test_sent", actor=actor, target=s, changes={})
    return s


# --- sending -------------------------------------------------------------------------------


def send_platform_mail(subject: str, body: str, to: list[str]) -> None:
    EmailMessage(subject=subject, body=body, from_email=settings.DEFAULT_FROM_EMAIL, to=to).send()


def send_store_mail(subject: str, body: str, to: list[str]) -> str:
    """Send for the current store. Returns which sender was used: "store" or "platform"."""
    tenant = current_tenant()
    assert tenant is not None, "send_store_mail needs a tenant context"
    s = StoreEmailSettings.objects.first()
    if s is not None and s.enabled and s.host:
        try:
            StoreSMTPBackend(_config(s)).send_messages(
                [_store_message(s, tenant.name, subject, body, to)]
            )
            if s.last_error:  # the server works again
                s.last_error, s.last_error_at = "", None
                s.save(update_fields=["last_error", "last_error_at", "updated_at"])
            return "store"
        except Exception as exc:
            log.warning("store SMTP failed for tenant %s: %s", tenant.pk, type(exc).__name__)
            s.last_error, s.last_error_at = friendly_error(exc), timezone.now()
            s.save(update_fields=["last_error", "last_error_at", "updated_at"])
    EmailMessage(
        subject=subject,
        body=body,
        from_email=formataddr((_clean_name(tenant.name), platform_from_address())),
        to=to,
        connection=get_connection(),
    ).send()
    return "platform"

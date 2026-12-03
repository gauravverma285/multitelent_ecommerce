"""Store email (SMTP) settings: validation, SSRF guard, secret handling, sending and fallback."""

from __future__ import annotations

import smtplib
import socket
from typing import Any

import pytest
from django.core import mail as django_mail

from apps.notifications import mail
from apps.notifications.models import StoreEmailSettings
from core.tenant_context import tenant_context

from .conftest import bearer, host
from .test_phase4_builder import owner

pytestmark = pytest.mark.django_db
PUBLIC_IP = "142.250.4.108"


def call(client, method, path, token, data=None):
    kwargs = {"format": "json"} if method != "get" else {}
    return getattr(client, method)(
        f"/api/v1/admin{path}", data or {}, HTTP_HOST=host("alpha"), **kwargs, **bearer(token)
    )


SETUP = {
    "enabled": True,
    "host": "smtp.example.com",
    "port": 587,
    "security": "starttls",
    "username": "shop@example.com",
    "password": "app-password-123",
    "from_name": "Alpha Shop",
    "reply_to": "help@example.com",
}


def _resolve_to(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    def fake(host: str, port: Any, *a: Any, **k: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(mail.socket, "getaddrinfo", fake)


class FakeSMTP:
    """Stands in for the pinned STARTTLS client; records what would be sent."""

    sent: list[tuple[str, list[str], bytes]] = []
    instances: list[FakeSMTP] = []
    fail_login = False

    def __init__(self, address: str, **kwargs: Any) -> None:
        self.address, self.calls = address, []
        FakeSMTP.instances.append(self)

    def connect(self, host: str, port: int) -> None:
        self.calls.append(("connect", host, port))

    def ehlo(self) -> None: ...

    def has_extn(self, name: str) -> bool:
        return True

    def starttls(self, context: Any = None) -> None:
        self.calls.append(("starttls",))

    def login(self, user: str, password: str) -> None:
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.calls.append(("login", user, password))

    def sendmail(self, frm: str, to: list[str], msg: bytes) -> None:
        FakeSMTP.sent.append((frm, to, msg))

    def quit(self) -> None: ...

    def close(self) -> None: ...


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSMTP]:
    FakeSMTP.sent, FakeSMTP.instances, FakeSMTP.fail_login = [], [], False
    monkeypatch.setattr(mail, "_PinnedSMTP", FakeSMTP)
    _resolve_to(monkeypatch, PUBLIC_IP)
    return FakeSMTP


def test_settings_save_encrypts_password_and_never_returns_it(client, tenant_a, monkeypatch):
    _resolve_to(monkeypatch, PUBLIC_IP)
    token = owner(client)
    assert call(client, "get", "/settings/email", token).json()["enabled"] is False
    r = call(client, "patch", "/settings/email", token, SETUP)
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["password_set"] is True and "password" not in body
    assert "app-password-123" not in r.content.decode()
    with tenant_context(tenant_a.tenant):
        s = StoreEmailSettings.objects.get()
        assert "app-password-123" not in s.password_enc
        assert mail._decrypt(s.password_enc) == "app-password-123"
    # Leaving the password out keeps it; other tenants never see this store's settings.
    call(client, "patch", "/settings/email", token, {"from_name": "Renamed"})
    with tenant_context(tenant_a.tenant):
        assert mail._decrypt(StoreEmailSettings.objects.get().password_enc) == "app-password-123"


def test_internal_or_odd_servers_are_rejected(client, tenant_a, monkeypatch):
    token = owner(client)
    _resolve_to(monkeypatch, "10.0.0.5")  # a public-looking name that points inside
    r = call(client, "patch", "/settings/email", token, SETUP)
    assert r.status_code == 400 and "host" in r.json()["fields"]
    _resolve_to(monkeypatch, PUBLIC_IP)
    for bad in ({"host": "127.0.0.1"}, {"host": "redis"}, {"port": 6379}, {"security": "none"}):
        r = call(client, "patch", "/settings/email", token, {**SETUP, **bad})
        assert r.status_code == 400, bad
    r = call(client, "patch", "/settings/email", token, {"enabled": True, "host": ""})
    assert r.status_code == 400


def test_connection_is_pinned_to_the_checked_address(monkeypatch):
    seen: list[Any] = []
    monkeypatch.setattr(
        mail.socket, "create_connection", lambda addr, *a, **k: seen.append(addr) or object()
    )
    client = mail._PinnedSMTP(PUBLIC_IP)
    client._get_socket("smtp.example.com", 587, 5)
    assert seen == [(PUBLIC_IP, 587)]


def test_tls_verifies_the_real_host_name(monkeypatch):
    # smtplib takes the STARTTLS server name from the constructor, not from connect().
    monkeypatch.setattr(smtplib.SMTP, "connect", lambda self, host, port, src=None: (220, b""))
    client = mail._PinnedSMTP(PUBLIC_IP)
    client.connect("smtp.example.com", 587)
    assert client._host == "smtp.example.com"


def test_store_mail_uses_the_store_server(client, tenant_a, fake_smtp):
    token = owner(client)
    assert call(client, "patch", "/settings/email", token, SETUP).status_code == 200
    with tenant_context(tenant_a.tenant):
        assert mail.send_store_mail("Hi", "Body", ["c@example.org"]) == "store"
    frm, to, raw = fake_smtp.sent[0]
    assert frm.endswith("<shop@example.com>") and to == ["c@example.org"]
    assert b"Reply-To: help@example.com" in raw
    assert fake_smtp.instances[0].address == PUBLIC_IP
    assert ("login", "shop@example.com", "app-password-123") in fake_smtp.instances[0].calls
    assert django_mail.outbox == []


def test_store_failure_falls_back_to_platform_sender(client, tenant_a, fake_smtp, settings):
    settings.DEFAULT_FROM_EMAIL = "Platform <platform@example.net>"
    token = owner(client)
    call(client, "patch", "/settings/email", token, SETUP)
    fake_smtp.fail_login = True
    with tenant_context(tenant_a.tenant):
        assert mail.send_store_mail("Hi", "Body", ["c@example.org"]) == "platform"
        s = StoreEmailSettings.objects.get()
        assert "username or password" in s.last_error
    (m,) = django_mail.outbox
    assert m.from_email.endswith("<platform@example.net>") and tenant_a.tenant.name in m.from_email
    fake_smtp.fail_login = False
    with tenant_context(tenant_a.tenant):
        assert mail.send_store_mail("Hi", "Body", ["c@example.org"]) == "store"
        assert StoreEmailSettings.objects.get().last_error == ""  # cleared once it works again


def test_without_store_settings_the_platform_sends(tenant_a, settings):
    settings.DEFAULT_FROM_EMAIL = "platform@example.net"
    with tenant_context(tenant_a.tenant):
        assert mail.send_store_mail("Hi", "Body", ["c@example.org"]) == "platform"
    assert django_mail.outbox[0].to == ["c@example.org"]


def test_send_test_reports_result_and_is_rate_limited(client, tenant_a, fake_smtp):
    token = owner(client)
    call(client, "patch", "/settings/email", token, SETUP)
    r = call(client, "post", "/settings/email/test", token)
    assert r.status_code == 200 and r.json()["last_test_ok"] is True
    assert fake_smtp.sent[0][1] == ["owner@alpha.test"]
    fake_smtp.fail_login = True
    r = call(client, "post", "/settings/email/test", token)
    assert r.status_code == 400 and "username or password" in r.json()["detail"]
    assert django_mail.outbox == []  # a test never falls back
    for _ in range(3):
        call(client, "post", "/settings/email/test", token)
    assert call(client, "post", "/settings/email/test", token).status_code == 429


def test_owner_invitation_goes_through_the_store_server(client, tenant_a, fake_smtp):
    from apps.accounts.models import OneTimeToken
    from apps.notifications.tasks import send_account_email

    token = owner(client)
    call(client, "patch", "/settings/email", token, SETUP)
    send_account_email.apply(
        kwargs={
            "tenant_id": str(tenant_a.tenant.pk),
            "user_id": str(tenant_a.owner.pk),
            "purpose": OneTimeToken.Purpose.PASSWORD_RESET,
        }
    )
    assert fake_smtp.sent and fake_smtp.sent[0][1] == ["owner@alpha.test"]

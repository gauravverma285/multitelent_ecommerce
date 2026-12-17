"""The HTTP POST to a store's endpoint, guarded against server-side request forgery.

Only public addresses are called: the host is resolved, every address must be public, and the
connection goes to that checked address (TLS still verifies the certificate for the host name),
so a DNS change between the check and the call cannot redirect it. Redirects are not followed.
Development may allow private hosts and plain HTTP (``WEBHOOKS_ALLOW_PRIVATE_TARGETS``, refused
in production) for a local test receiver.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
import urllib.parse
from dataclasses import dataclass

from django.conf import settings

TIMEOUT = 10.0
EXCERPT = 500


class TargetNotAllowed(Exception):
    pass


class DeliveryFailed(Exception):
    pass


@dataclass(slots=True)
class Result:
    status: int
    excerpt: str
    duration_ms: int


def _allow_private() -> bool:
    return bool(getattr(settings, "WEBHOOKS_ALLOW_PRIVATE_TARGETS", False))


def check_url(url: str) -> urllib.parse.SplitResult:
    """Static checks when an endpoint is saved (and again before every call)."""
    parts = urllib.parse.urlsplit(url)
    schemes = ("https", "http") if _allow_private() else ("https",)
    if parts.scheme not in schemes:
        raise TargetNotAllowed("Use an https:// address.")
    if not parts.hostname:
        raise TargetNotAllowed("Enter a full address, e.g. https://example.com/hooks.")
    if parts.username or parts.password:
        raise TargetNotAllowed("Do not put a user name or password in the address.")
    if parts.fragment:
        raise TargetNotAllowed("Remove the # part of the address.")
    try:
        literal = ipaddress.ip_address(parts.hostname)
    except ValueError:
        literal = None
    if literal is not None and not literal.is_global and not _allow_private():
        raise TargetNotAllowed("Use a public address, not a private or local one.")
    if parts.hostname.lower() in ("localhost",) and not _allow_private():
        raise TargetNotAllowed("Use a public address, not a private or local one.")
    return parts


def _resolve(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise DeliveryFailed("The endpoint's host name could not be found.") from exc
    addresses = sorted({str(info[4][0]) for info in infos})
    if not addresses:
        raise DeliveryFailed("The endpoint's host name could not be found.")
    if not _allow_private():
        for a in addresses:
            if not ipaddress.ip_address(a.split("%")[0]).is_global:
                raise TargetNotAllowed("The endpoint resolves to a private or local address.")
    return addresses[0]


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._address = address

    def connect(self) -> None:
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)  # type: ignore[attr-defined]


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host: str, port: int, address: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._address = address

    def connect(self) -> None:
        self.sock = socket.create_connection((self._address, self.port), self.timeout)


def post(url: str, body: bytes, headers: dict[str, str]) -> Result:
    """POST once. Returns the answer (any status); raises when nothing came back."""
    parts = check_url(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    address = _resolve(parts.hostname or "", port)
    conn_cls = _PinnedHTTPS if parts.scheme == "https" else _PinnedHTTP
    conn = conn_cls(parts.hostname or "", port, address, TIMEOUT)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    started = time.monotonic()
    try:
        conn.request("POST", path, body=body, headers=headers)
        res = conn.getresponse()
        excerpt = res.read(EXCERPT).decode(errors="replace")
        return Result(res.status, excerpt, int((time.monotonic() - started) * 1000))
    except ssl.SSLError as exc:
        raise DeliveryFailed(f"TLS error: {exc.reason or exc}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise DeliveryFailed(f"No answer from the endpoint: {exc}") from exc
    finally:
        conn.close()

"""Outbound HTTPS calls to providers, logged per account.

Provider base URLs are fixed in each driver (the mode picks test or live); no user-typed URL is
ever called from here. Redirects are not followed, every call has a timeout, and the call log
keeps only the method, the path (no query string, which can carry tokens), the status and the
duration.
"""

from __future__ import annotations

import contextlib
import json as jsonlib
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from apps.integrations.models import IntegrationAccount

DEFAULT_TIMEOUT = 15.0
USER_AGENT = "CommercePlatform/1.0 (+integrations)"
_time_cap: ContextVar[float | None] = ContextVar("integrations_time_cap", default=None)


@contextlib.contextmanager
def time_limit(seconds: float) -> Iterator[None]:
    """Cap the timeout of every provider call inside the block (e.g. at checkout)."""
    token = _time_cap.set(seconds)
    try:
        yield
    finally:
        _time_cap.reset(token)


class ProviderUnreachable(Exception):
    """The provider could not be reached (DNS, connection, timeout)."""


@dataclass(slots=True)
class HttpResponse:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def json(self) -> Any:
        try:
            return jsonlib.loads(self.body.decode() or "null")
        except (ValueError, UnicodeDecodeError):
            return None

    def text(self, limit: int = 300) -> str:
        return self.body.decode(errors="replace")[:limit]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def send(
    method: str, url: str, *, headers: dict[str, str], body: bytes | None, timeout: float
) -> HttpResponse:
    """The single network call. Tests replace it; nothing else touches the network."""
    if not url.startswith("https://"):
        raise ProviderUnreachable("Only HTTPS provider endpoints are allowed.")
    req = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310
    try:
        with _opener.open(req, timeout=timeout) as res:
            return HttpResponse(res.status, res.read(), dict(res.headers.items()))
    except urllib.error.HTTPError as exc:
        return HttpResponse(exc.code, exc.read() or b"", dict(exc.headers.items()))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderUnreachable(f"Could not reach the provider: {reason}") from exc


def call(
    account: IntegrationAccount,
    method: str,
    url: str,
    *,
    json: Any = None,
    form: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> HttpResponse:
    """Call a provider for ``account`` and log it. Non-2xx answers are returned, not raised."""
    from apps.integrations.models import IntegrationCall

    cap = _time_cap.get()
    if cap is not None:
        timeout = min(timeout, cap)
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    body: bytes | None = None
    if json is not None:
        body = jsonlib.dumps(json).encode()
        hdrs.setdefault("Content-Type", "application/json")
    elif form is not None:
        body = urllib.parse.urlencode(form).encode()
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    path = urllib.parse.urlsplit(url).path[:300]
    started = time.monotonic()
    try:
        res = send(method, url, headers=hdrs, body=body, timeout=timeout)
    except ProviderUnreachable as exc:
        _log(IntegrationCall, account, method, path, None, started, str(exc))
        raise
    _log(IntegrationCall, account, method, path, res.status, started, "" if res.ok else res.text())
    return res


def _log(
    model: Any, account: Any, method: str, path: str, status: int | None, started: float, error: str
) -> None:
    model.objects.create(
        tenant_id=account.tenant_id,
        account=account,
        method=method.upper()[:8],
        path=path,
        status_code=status,
        ok=status is not None and 200 <= status < 300,
        duration_ms=int((time.monotonic() - started) * 1000),
        error=error[:300],
    )

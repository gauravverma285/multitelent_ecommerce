"""Namespaced cache keys.

Application code must build cache keys with these helpers and never call
``django.core.cache.cache`` with hand-written keys. A test enforces this.

* ``t:{tenant_id}:{namespace}:{key}`` - tenant data
* ``p:{namespace}:{key}``             - platform data (e.g. host resolution)
"""

from __future__ import annotations

import uuid
from typing import Any

from django.core.cache import cache

from core.tenant_context import require_tenant_id


def tenant_key(namespace: str, key: str = "", *, tenant_id: uuid.UUID | None = None) -> str:
    tid = tenant_id or require_tenant_id()
    return f"t:{tid}:{namespace}:{key}"


def platform_key(namespace: str, key: str = "") -> str:
    return f"p:{namespace}:{key}"


class TenantCache:
    """Cache wrapper bound to the current tenant context."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace

    def get(self, key: str, default: Any = None) -> Any:
        return cache.get(tenant_key(self.namespace, key), default)

    def set(self, key: str, value: Any, timeout: int | None = 300) -> None:
        cache.set(tenant_key(self.namespace, key), value, timeout)

    def delete(self, key: str) -> None:
        cache.delete(tenant_key(self.namespace, key))


class PlatformCache:
    def __init__(self, namespace: str) -> None:
        self.namespace = namespace

    def get(self, key: str, default: Any = None) -> Any:
        return cache.get(platform_key(self.namespace, key), default)

    def set(self, key: str, value: Any, timeout: int | None = 300) -> None:
        cache.set(platform_key(self.namespace, key), value, timeout)

    def delete(self, key: str) -> None:
        cache.delete(platform_key(self.namespace, key))

    def incr(self, key: str, timeout: int) -> int:
        full = platform_key(self.namespace, key)
        if cache.add(full, 1, timeout):
            return 1
        try:
            return int(cache.incr(full))
        except ValueError:  # expired between add() and incr()
            cache.set(full, 1, timeout)
            return 1

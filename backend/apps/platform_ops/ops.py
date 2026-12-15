"""Operational checks for alerting (Phase 16).

``manage.py ops_check`` runs these from the host's cron (deploy/eco/ops/ops-check.sh), which adds
host-level checks (disk, backups, certificates) and sends alerts with ``manage.py send_ops_alert``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import connection

from core.cache import platform_key

HEARTBEAT_KEY = platform_key("ops", "heartbeat")
HEARTBEAT_MAX_AGE = 5 * 60  # the beat task runs every minute
QUEUE_MAX = 500


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def beat() -> None:
    """Called every minute by Celery beat through the worker: proves both are running."""
    cache.set(HEARTBEAT_KEY, time.time(), 24 * 3600)


def _database() -> Check:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return Check("database", True, "reachable")
    except Exception as exc:
        return Check("database", False, type(exc).__name__)


def _cache() -> Check:
    try:
        key = platform_key("ops", "probe")
        cache.set(key, "1", 10)
        ok = cache.get(key) == "1"
        return Check("cache", ok, "reachable" if ok else "read back failed")
    except Exception as exc:
        return Check("cache", False, type(exc).__name__)


def _workers() -> Check:
    try:
        last = cache.get(HEARTBEAT_KEY)
    except Exception as exc:
        return Check("workers", False, type(exc).__name__)
    if last is None:
        return Check("workers", False, "no heartbeat from Celery beat/worker")
    age = int(time.time() - float(last))
    ok = age <= HEARTBEAT_MAX_AGE
    return Check("workers", ok, f"last heartbeat {age}s ago")


def _queue() -> Check:
    url = settings.CELERY_BROKER_URL
    if not url.startswith("redis"):
        return Check("queue", True, "not a Redis broker; skipped")
    try:
        import redis

        client: Any = redis.Redis.from_url(url, socket_timeout=3)
        waiting = int(client.llen("celery"))
    except Exception as exc:
        return Check("queue", False, type(exc).__name__)
    return Check("queue", waiting <= QUEUE_MAX, f"{waiting} task(s) waiting")


def run_checks() -> list[Check]:
    return [_database(), _cache(), _workers(), _queue()]

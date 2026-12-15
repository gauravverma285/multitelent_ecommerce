"""Phase 16: health checks and alert emails for the host's monitoring script."""

from __future__ import annotations

import io
import time

import pytest
from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command

from apps.platform_ops import ops
from apps.platform_ops.tasks import ops_heartbeat

pytestmark = pytest.mark.django_db


def _run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    try:
        call_command("ops_check", *args, stdout=out)
        code = 0
    except SystemExit as exc:
        code = int(exc.code or 0)
    return code, out.getvalue()


@pytest.fixture(autouse=True)
def _no_redis_broker(settings):
    settings.CELERY_BROKER_URL = "memory://"


def test_missing_heartbeat_fails_then_beat_task_fixes_it():
    code, out = _run()
    assert code == 1
    assert "FAIL workers: no heartbeat" in out
    assert "OK   database" in out and "OK   cache" in out

    ops_heartbeat.delay()  # eager in tests: beat -> worker
    code, out = _run("--json")
    assert code == 0, out
    assert '"check": "workers", "ok": true' in out


def test_stale_heartbeat_fails():
    cache.set(ops.HEARTBEAT_KEY, time.time() - ops.HEARTBEAT_MAX_AGE - 60, 3600)
    code, out = _run()
    assert code == 1 and "FAIL workers: last heartbeat" in out


def test_alert_goes_to_platform_owners(platform_admin):
    call_command("send_ops_alert", "--subject", "Disk 92% full", "--body", "Free some space.")
    assert len(mail.outbox) == 1
    msg = mail.outbox[0]
    assert msg.to == [platform_admin.email]
    assert msg.subject == "[ops] Disk 92% full"
    assert msg.body == "Free some space."


def test_alert_recipients_can_be_configured(settings, platform_admin):
    settings.OPS_ALERT_EMAILS = ["oncall@example.com"]
    settings.OPS_ALERT_PREFIX = "[eco.atro.in]"
    call_command("send_ops_alert", "--subject", "Backup missing", "--body", "x")
    assert mail.outbox[0].to == ["oncall@example.com"]
    assert mail.outbox[0].subject == "[eco.atro.in] Backup missing"


def test_alert_without_recipients_is_an_error():
    with pytest.raises(CommandError, match="No recipients"):
        call_command("send_ops_alert", "--subject", "x", "--body", "y")


def test_operator_can_attach_a_domain(tenant_a, tenant_b, client):
    from apps.tenancy.models import TenantDomain
    from core.tenant_context import rls_bypass

    out = io.StringIO()
    args = ["--store", "alpha", "--domain", "Staging.Example.com", "--primary"]
    call_command("attach_domain", *args, stdout=out)
    assert "staging.example.com -> alpha (verified, primary)" in out.getvalue()
    with rls_bypass():
        d = TenantDomain.objects.get(domain="staging.example.com")
        assert d.is_verified and d.is_primary
        assert TenantDomain.objects.filter(tenant=tenant_a.tenant, is_primary=True).count() == 1
    # The store answers on the new host; another store cannot take it.
    boot = client.get("/api/v1/store/bootstrap", HTTP_HOST="staging.example.com").json()
    assert boot["tenant"]["slug"] == "alpha"
    with pytest.raises(CommandError, match="another store"):
        call_command("attach_domain", "--store", "bravo", "--domain", "staging.example.com")

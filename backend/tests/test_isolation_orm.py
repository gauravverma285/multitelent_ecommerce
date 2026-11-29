"""ORM-level tenant isolation, cache namespacing, background tasks, storage paths."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from celery import shared_task

from apps.accounts.models import User
from apps.modules.models import Module, TenantModule
from apps.tenancy.models import Tenant
from apps.tenancy.services import set_tenant_status
from core.cache import TenantCache, tenant_key
from core.storage import tenant_upload_path
from core.tasks import TenantTask
from core.tenant_context import (
    CrossTenantWriteError,
    TenantContextError,
    current_tenant_id,
    no_context,
    platform_context,
    rls_bypass,
    tenant_context,
)

pytestmark = pytest.mark.django_db


def test_tenant_owned_query_without_context_raises(tenant_a) -> None:
    with no_context(), pytest.raises(TenantContextError):
        list(TenantModule.objects.all())


def test_tenant_owned_query_in_platform_context_raises(tenant_a) -> None:
    with platform_context(), pytest.raises(TenantContextError):
        TenantModule.objects.count()


def test_manager_filters_to_current_tenant(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant):
        ids = set(TenantModule.objects.values_list("tenant_id", flat=True))
    assert ids == {tenant_a.tenant.pk}


def test_save_assigns_current_tenant(tenant_a) -> None:
    with rls_bypass():
        TenantModule.objects.all().delete()
        module = Module.objects.get(code="multivendor")
    with tenant_context(tenant_a.tenant):
        tm = TenantModule(module=module)
        tm.save()
    assert tm.tenant_id == tenant_a.tenant.pk


def test_save_for_other_tenant_is_refused(tenant_a, tenant_b) -> None:
    with rls_bypass():
        module = Module.objects.get(code="multivendor")
    with tenant_context(tenant_a.tenant), pytest.raises(CrossTenantWriteError):
        TenantModule(module=module, tenant=tenant_b.tenant).save()


def test_platform_context_cannot_write_tenant_rows(tenant_a) -> None:
    with platform_context(), pytest.raises(CrossTenantWriteError):
        User(principal_type="customer", email="x@y.z", tenant=tenant_a.tenant).save()


def test_users_are_scoped(tenant_a, tenant_b, platform_admin) -> None:
    with tenant_context(tenant_b.tenant):
        assert not User.objects.filter(email="owner@alpha.test").exists()
        assert not User.objects.filter(pk=platform_admin.pk).exists()
    with platform_context():
        assert list(User.objects.values_list("email", flat=True)) == ["root@platform.test"]


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
def test_tenant_cache_keys_are_namespaced(tenant_a, tenant_b) -> None:
    with tenant_context(tenant_a.tenant):
        TenantCache("demo").set("k", "alpha")
        assert tenant_key("demo", "k").startswith(f"t:{tenant_a.tenant.pk}:")
    with tenant_context(tenant_b.tenant):
        assert TenantCache("demo").get("k") is None


def test_tenant_cache_requires_context() -> None:
    with pytest.raises(TenantContextError):
        tenant_key("demo", "k")


def test_no_hand_written_cache_keys_in_apps() -> None:
    """Apps must build cache keys via core.cache helpers, never string literals."""
    # Matches Django's raw `cache` object only; namespaced wrappers (`_cache = PlatformCache(...)`)
    # prefix keys themselves.
    pattern = re.compile(r"(?<![\w.])cache\.(get|set|add|delete|incr)\(\s*f?[\"']")
    root = Path(__file__).resolve().parent.parent / "apps"
    offenders = [
        str(p)
        for p in root.rglob("*.py")
        if "tests" not in p.parts and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
@shared_task(base=TenantTask, bind=True)
def _probe_task(self: TenantTask, *, tenant_id: str) -> str | None:
    tid = current_tenant_id()
    return str(tid) if tid else None


def test_tenant_task_runs_inside_tenant_context(tenant_a) -> None:
    result = _probe_task.apply(kwargs={"tenant_id": str(tenant_a.tenant.pk)}).get()
    assert result == str(tenant_a.tenant.pk)


def test_tenant_task_requires_tenant_id() -> None:
    with pytest.raises(TenantContextError):
        _probe_task.apply(kwargs={}, throw=True).get()


def test_tenant_task_skips_suspended_tenant(tenant_a) -> None:
    set_tenant_status(tenant_a.tenant, Tenant.Status.SUSPENDED)
    assert _probe_task.apply(kwargs={"tenant_id": str(tenant_a.tenant.pk)}).get() is None


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
def test_upload_paths_are_tenant_prefixed(tenant_a) -> None:
    with tenant_context(tenant_a.tenant):
        path = tenant_upload_path("../../etc", "photo.JPG")
    assert path.startswith(f"tenants/{tenant_a.tenant.pk}/etc/")
    assert path.endswith(".jpg")
    assert ".." not in path

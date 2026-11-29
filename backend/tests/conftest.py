from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from apps.accounts.models import PrincipalType, User
from apps.rbac.services import assign_role, bootstrap_platform_owner_role
from apps.tenancy.services import TenantCreated, create_tenant
from core.tenant_context import platform_context, tenant_context

PASSWORD = "Sup3r-Secret-Pass!"
CONSOLE = "console.localhost"


def host(slug: str) -> str:
    return f"{slug}.localhost"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    cache.clear()


@pytest.fixture
def client() -> APIClient:
    return APIClient()


@pytest.fixture
def make_tenant(db: Any) -> Callable[..., TenantCreated]:
    def _make(slug: str, **kwargs: Any) -> TenantCreated:
        return create_tenant(
            slug=slug,
            name=kwargs.pop("name", slug.title()),
            owner_email=kwargs.pop("owner_email", f"owner@{slug}.test"),
            owner_password=kwargs.pop("owner_password", PASSWORD),
            **kwargs,
        )

    return _make


@pytest.fixture
def tenant_a(make_tenant: Callable[..., TenantCreated]) -> TenantCreated:
    return make_tenant("alpha")


@pytest.fixture
def tenant_b(make_tenant: Callable[..., TenantCreated]) -> TenantCreated:
    return make_tenant("bravo")


@pytest.fixture
def platform_admin(db: Any) -> User:
    with platform_context():
        user = User(principal_type=PrincipalType.PLATFORM_STAFF, email="root@platform.test")
        user.set_password(PASSWORD)
        user.save()
        assign_role(user, bootstrap_platform_owner_role())
    return user


@pytest.fixture
def make_customer() -> Callable[..., User]:
    def _make(created: TenantCreated, email: str = "shopper@example.com") -> User:
        with tenant_context(created.tenant):
            user = User(principal_type=PrincipalType.CUSTOMER, email=email)
            user.set_password(PASSWORD)
            user.save()
        return user

    return _make


def login(
    client: APIClient,
    *,
    prefix: str,
    host_name: str,
    email: str,
    password: str = PASSWORD,
    transport: str = "body",
) -> Any:
    return client.post(
        f"{prefix}/auth/login",
        {"email": email, "password": password, "token_transport": transport},
        format="json",
        HTTP_HOST=host_name,
    )


def bearer(token: str) -> dict[str, str]:
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


@pytest.fixture
def make_plan(db: Any) -> Callable[..., Any]:
    from apps.modules.models import Module
    from apps.subscriptions.models import Plan

    def _make(code: str = "growth", modules: tuple[str, ...] = (), **kwargs: Any) -> Plan:
        plan = Plan.objects.create(code=code, name=kwargs.pop("name", code.title()), **kwargs)
        if modules:
            plan.modules.set(Module.objects.filter(code__in=modules))
        return plan

    return _make

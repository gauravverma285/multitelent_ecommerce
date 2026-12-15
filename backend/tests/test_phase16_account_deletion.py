"""Phase 16: shoppers can delete their account (Google Play requirement, DPDP Act)."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.accounts.models import AuthSession, User
from apps.audit.models import AuditLog
from apps.customers.models import Address
from apps.notifications.models import DeviceToken
from apps.orders.models import Order
from core.tenant_context import tenant_context

from .conftest import PASSWORD, bearer, host, login

pytestmark = pytest.mark.django_db

STORE = "/api/v1/store"
ADMIN = "/api/v1/admin"
EMAIL = "shopper@example.com"


def _sign_in(client) -> str:
    r = login(client, prefix=STORE, host_name=host("alpha"), email=EMAIL)
    assert r.status_code == 200, r.json()
    return r.json()["access_token"]


def _delete(client, token: str, password: str = PASSWORD):
    return client.post(
        f"{STORE}/account/delete",
        {"password": password},
        format="json",
        HTTP_HOST=host("alpha"),
        **bearer(token),
    )


def _me(client, token: str):
    return client.get(f"{STORE}/auth/me", HTTP_HOST=host("alpha"), **bearer(token))


def _seed(tenant, user: User) -> Order:
    with tenant_context(tenant):
        Address.objects.create(
            customer=user,
            full_name="Asha Rao",
            phone="9876543210",
            line1="12 MG Road",
            city="Bengaluru",
            state="Karnataka",
            postal_code="560001",
        )
        DeviceToken.objects.create(
            user=user, app="customer", platform="android", token="tok", last_seen_at=timezone.now()
        )
        return Order.objects.create(
            number="ORD-9001",
            customer=user,
            email=EMAIL,
            status=Order.Status.CONFIRMED,
            payment_method="cod",
            payment_status="cod_pending",
            subtotal=10,
            total=10,
            shipping_address={"full_name": "Asha Rao"},
            billing_address={},
        )


def test_wrong_password_changes_nothing(client, tenant_a, make_customer) -> None:
    user = make_customer(tenant_a)
    _seed(tenant_a.tenant, user)
    token = _sign_in(client)
    r = _delete(client, token, password="not-my-password")
    assert r.status_code == 400 and r.json()["code"] == "invalid_credentials"
    with tenant_context(tenant_a.tenant):
        user.refresh_from_db()
        assert user.email == EMAIL and user.is_active
        assert Address.objects.filter(customer=user).count() == 1
    assert _me(client, token).status_code == 200


def test_delete_erases_personal_data_and_keeps_orders(
    client, tenant_a, tenant_b, make_customer
) -> None:
    user = make_customer(tenant_a)
    user_b = make_customer(tenant_b)  # same email in another store: untouched
    order = _seed(tenant_a.tenant, user)
    with tenant_context(tenant_a.tenant):
        User.objects.filter(pk=user.pk).update(first_name="Asha", phone="9876543210")
    token = _sign_in(client)

    r = _delete(client, token)
    assert r.status_code == 204

    with tenant_context(tenant_a.tenant):
        user.refresh_from_db()
        assert user.email == f"deleted-{user.pk.hex}@deleted.invalid"
        assert (user.first_name, user.last_name, user.phone) == ("", "", "")
        assert not user.is_active and not user.has_usable_password()
        assert not Address.objects.filter(customer=user).exists()
        assert not DeviceToken.objects.filter(user=user).exists()
        assert not AuthSession.objects.filter(user=user, revoked_at__isnull=True).exists()
        # The order stays for tax records, still linked to the emptied account.
        kept = Order.objects.get(pk=order.pk)
        assert kept.customer_id == user.pk and kept.total == 10
        entry = AuditLog.objects.get(action="account.deleted")
        assert entry.target_id == str(user.pk) and EMAIL not in str(entry.changes)

    # The old access token and the old password stop working.
    assert _me(client, token).status_code == 401
    assert login(client, prefix=STORE, host_name=host("alpha"), email=EMAIL).status_code == 401

    # The same email can sign up again, as a new account.
    again = client.post(
        f"{STORE}/auth/register",
        {"email": EMAIL, "password": PASSWORD, "token_transport": "body"},
        format="json",
        HTTP_HOST=host("alpha"),
    )
    assert again.status_code == 201, again.json()
    assert again.json()["user"]["id"] != str(user.pk)

    with tenant_context(tenant_b.tenant):
        user_b.refresh_from_db()
        assert user_b.email == EMAIL and user_b.is_active


def test_only_shoppers_can_use_it(client, tenant_a) -> None:
    r = login(client, prefix=ADMIN, host_name=host("alpha"), email="owner@alpha.test")
    staff_token = r.json()["access_token"]
    r = _delete(client, staff_token)
    assert r.status_code in (401, 403)
    anonymous = client.post(
        f"{STORE}/account/delete", {"password": PASSWORD}, format="json", HTTP_HOST=host("alpha")
    )
    assert anonymous.status_code in (401, 403)

"""Phase 14 step 5: referrals (codes, friend and referrer rewards, fraud limits, review)."""

# ruff: noqa: F811  (fixtures are imported from earlier phases' tests)
from __future__ import annotations

import re
from datetime import timedelta

import pytest
from django.core import mail
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import User
from apps.promotions.models import Coupon
from apps.referrals import services
from apps.referrals.models import Referral
from core.tenant_context import tenant_context

from .conftest import PASSWORD, host
from .test_phase3_rbac import make_staff, token_for
from .test_phase5_catalog import call
from .test_phase8_orders import ADDRESS, add, checkout, customer, shop, store  # noqa: F401
from .test_phase13_couriers import enable
from .test_phase14_loyalty import deliver

pytestmark = pytest.mark.django_db
S = "/api/v1/store"
OTHER = {**ADDRESS, "full_name": "Ravi Kumar", "line1": "4 Park Street", "postal_code": "700016"}


def on(client, staff, tenant, make_plan, modules=("referrals",), **settings):
    enable(tenant, make_plan, modules=modules, name="referrals")
    call(client, "patch", "/settings/checkout", staff, {"return_window_days": 7})
    if settings:
        r = call(client, "patch", "/referrals/settings", staff, settings)
        assert r.status_code == 200, r.json()


def restock(client, shop, quantity=20) -> None:
    body = {
        "variant": shop["variant"],
        "location": shop["location"]["id"],
        "quantity_change": quantity,
        "reason": "found",
    }
    assert call(client, "post", "/inventory/stock/adjust", shop["staff"], body).status_code == 201


def my_code(client, token) -> str:
    body = store(client, "get", "/referrals", token).json()
    assert body["enabled"] is True, body
    return body["account"]["code"]


def register(client, email, code="", verify=True, phone="", **headers) -> str:
    """Sign up (optionally with a code) and verify the email. Returns the access token."""
    body = {
        "email": email,
        "password": PASSWORD,
        "first_name": email.split("@")[0].split(".")[0].title(),
        "token_transport": "body",
    }
    if code:
        body["referral_code"] = code
    if phone:
        body["phone"] = phone
    with TestCase.captureOnCommitCallbacks(execute=True):
        r = client.post(
            f"{S}/auth/register", body, format="json", HTTP_HOST=host("alpha"), **headers
        )
    assert r.status_code == 201, r.json()
    token = r.json()["access_token"]
    if verify:
        raw = re.search(r"token=([A-Za-z0-9_-]+)", mail.outbox[-1].body).group(1)
        v = client.post(
            f"{S}/auth/verify-email", {"token": raw}, format="json", HTTP_HOST=host("alpha")
        )
        assert v.status_code == 204
    return token


def first_order(client, token, shop, qty=2, address=OTHER, coupon="") -> str:
    add(client, token, shop["variant"], qty)
    if coupon:
        r = store(client, "post", "/cart/coupon", token, {"code": coupon})
        assert r.status_code == 200, r.json()
    r = checkout(client, token, address=address)
    assert r.status_code == 201, r.json()
    return r.json()["order"]["id"]


def referral(tenant, email) -> Referral:
    with tenant_context(tenant.tenant):
        return Referral.objects.select_related("friend_coupon", "referrer_coupon").get(
            friend__email=email
        )


def release(tenant, days=0) -> int:
    with tenant_context(tenant.tenant):
        return services.release_due(timezone.now() + timedelta(days=days))


def test_module_gate_and_settings(client, shop, tenant_a, make_plan) -> None:
    staff = shop["staff"]
    assert call(client, "get", "/referrals/settings", staff).status_code == 403
    off = store(client, "get", "/referrals").json()
    assert off["enabled"] is False and off["account"] is None
    assert store(client, "get", "/referrals/codes/ABCDEFGH").status_code == 404

    on(client, staff, tenant_a, make_plan)
    s = call(client, "get", "/referrals/settings", staff).json()
    assert s["friend_reward"] == "percent" and s["monthly_cap"] == 10
    bad = call(
        client,
        "patch",
        "/referrals/settings",
        staff,
        {"friend_reward_value": "150", "referrer_reward": "points", "monthly_cap": 0},
    )
    assert bad.status_code == 400
    fields = bad.json()["fields"]
    assert "friend_reward_value" in fields and "monthly_cap" in fields
    assert "Loyalty" in fields["referrer_reward"][0]  # points need the loyalty module
    public = store(client, "get", "/referrals").json()
    assert public["friend_offer"] == "10% off your first order of ₹500 or more"
    assert public["referrer_offer"] == "₹100 off" and public["account"] is None


def test_full_flow_coupon_rewards(
    client, shop, tenant_a, make_plan, make_customer, django_capture_on_commit_callbacks
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan)
    referrer = customer(client, make_customer, tenant_a, email="asha@example.com")
    code = my_code(client, referrer)
    assert my_code(client, referrer) == code and len(code) == 8  # stable
    check = store(client, "get", f"/referrals/codes/{code.lower()}").json()
    assert check["valid"] is True and check["code"] == code
    assert store(client, "get", "/referrals/codes/NOPE2345").json()["valid"] is False

    friend = register(client, "ravi@example.com", code)
    ref = referral(tenant_a, "ravi@example.com")
    assert ref.status == "pending" and ref.friend_coupon is not None
    welcome = ref.friend_coupon
    assert welcome.kind == Coupon.Kind.PERCENTAGE and welcome.value == 10
    assert welcome.first_order_only and welcome.usage_limit == 1
    assert welcome.customer_ids == [ref.friend_id]

    # The welcome coupon is the friend's alone.
    r = store(client, "post", "/cart/coupon", referrer, {"code": welcome.code})
    assert r.status_code >= 400

    # It applies by itself to the friend's first order (and to nobody else's cart).
    add(client, referrer, shop["variant"], 2)
    assert store(client, "get", "/cart", referrer).json()["discount_total"] == "0.00"
    oid = first_order(client, friend, shop)
    with tenant_context(tenant_a.tenant):
        from apps.orders.models import Order

        assert Order.objects.get(pk=oid).discount_total == 50
    assert referral(tenant_a, "ravi@example.com").status == "pending"
    deliver(client, staff, oid)
    ref = referral(tenant_a, "ravi@example.com")
    assert ref.status == "qualifying" and ref.order_id is not None
    assert release(tenant_a) == 0  # the return window has not passed
    with django_capture_on_commit_callbacks(execute=True):
        assert release(tenant_a, days=8) == 1
    ref = referral(tenant_a, "ravi@example.com")
    assert ref.status == "rewarded" and ref.referrer_coupon is not None
    reward = ref.referrer_coupon
    assert reward.kind == Coupon.Kind.FIXED and reward.value == 100
    assert reward.customer_ids == [ref.referrer_id] and not reward.first_order_only
    assert reward.code in mail.outbox[-1].body and mail.outbox[-1].to == ["asha@example.com"]
    assert release(tenant_a, days=9) == 0  # once

    mine = store(client, "get", "/referrals", referrer).json()["account"]
    assert mine["rewarded"] == 1
    assert mine["referrals"][0]["friend"] == "Ravi"
    assert mine["referrals"][0]["reward"] == f"Coupon {reward.code}"
    assert "ravi@example.com" not in str(mine)  # friends' emails stay private

    listing = call(client, "get", "/referrals", staff).json()
    assert listing["counts"]["rewarded"] == 1
    assert listing["top_referrers"][0]["email"] == "asha@example.com"
    assert listing["results"][0]["referrer_coupon_code"] == reward.code


def test_link_cookie_and_one_referral_per_friend(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    on(client, shop["staff"], tenant_a, make_plan)
    a = my_code(client, customer(client, make_customer, tenant_a, email="asha@example.com"))
    client.cookies["ref"] = a
    register(client, "ravi@example.com")
    del client.cookies["ref"]
    assert referral(tenant_a, "ravi@example.com").code == a
    # No code, no referral; an unknown code is ignored without failing sign-up.
    register(client, "meera@example.com", "ZZZZZZZZ")
    with tenant_context(tenant_a.tenant):
        assert not Referral.objects.filter(friend__email="meera@example.com").exists()
        ravi = User.objects.get(email="ravi@example.com", principal_type="customer")
    # A second code for the same friend is not recorded.
    b = my_code(client, customer(client, make_customer, tenant_a, email="kiran@example.com"))
    with tenant_context(tenant_a.tenant):
        assert services.on_signup(ravi, b) is None
        assert Referral.objects.filter(friend=ravi).count() == 1


def test_fraud_limits_are_refused_with_reasons(
    client, shop, tenant_a, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan)
    restock(client, shop)
    asha = customer(client, make_customer, tenant_a, email="asha.rao@gmail.com")
    code = my_code(client, asha)

    # The same mailbox (dots and +tags ignored for Gmail): refused at once, no welcome reward.
    register(client, "asharao+2@gmail.com", code)
    ref = referral(tenant_a, "asharao+2@gmail.com")
    assert ref.status == "refused" and "same email" in ref.reason
    assert ref.friend_coupon is None

    # Sent to the referrer's address (from the referrer's own earlier order).
    add(client, asha, shop["variant"], 1)
    assert checkout(client, asha).status_code == 201
    ravi = register(client, "ravi@example.com", code)
    deliver(client, staff, first_order(client, ravi, shop, address=ADDRESS))
    ref = referral(tenant_a, "ravi@example.com")
    assert ref.status == "refused" and "referrer's address" in ref.reason

    # Under the minimum order value.
    meera = register(client, "meera@example.com", code)
    deliver(client, staff, first_order(client, meera, shop, qty=1))
    ref = referral(tenant_a, "meera@example.com")
    assert ref.status == "refused" and "minimum" in ref.reason

    # Returned (refunded) before the window ended.
    kiran = register(client, "kiran@example.com", code)
    oid = first_order(client, kiran, shop)
    deliver(client, staff, oid)
    assert referral(tenant_a, "kiran@example.com").status == "qualifying"
    r = call(client, "post", f"/orders/{oid}/refund", staff, {"amount": "300", "reason": "return"})
    assert r.status_code == 200, r.json()
    ref = referral(tenant_a, "kiran@example.com")
    assert ref.status == "refused" and "returned" in ref.reason
    assert release(tenant_a, days=8) == 0

    listing = call(client, "get", "/referrals?status=refused", staff).json()
    assert listing["counts"]["refused"] == 4 and len(listing["results"]) == 4
    assert all(row["reason"] for row in listing["results"])
    mine = store(client, "get", "/referrals", asha).json()["account"]["referrals"]
    assert {row["status_label"] for row in mine} == {"Not eligible"}


def test_monthly_cap_and_staff_review(
    client, shop, tenant_a, make_plan, make_customer, django_capture_on_commit_callbacks
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan, monthly_cap=1, review_required=True)
    code = my_code(client, customer(client, make_customer, tenant_a, email="asha@example.com"))
    for email in ("ravi@example.com", "meera@example.com"):
        token = register(client, email, code)
        deliver(client, staff, first_order(client, token, shop))
    assert release(tenant_a, days=8) == 2
    first, second = referral(tenant_a, "ravi@example.com"), referral(tenant_a, "meera@example.com")
    assert first.status == second.status == "review"

    # Refusing needs a reason; approving needs the approve permission.
    assert (
        call(client, "post", f"/referrals/{first.pk}/refuse", staff, {"reason": ""}).status_code
        == 400
    )
    with django_capture_on_commit_callbacks(execute=True):
        r = call(client, "post", f"/referrals/{first.pk}/approve", staff)
    assert r.status_code == 200 and r.json()["status"] == "rewarded", r.json()
    assert r.json()["referrer_coupon_code"].startswith("REF")
    again = call(client, "post", f"/referrals/{first.pk}/approve", staff)
    assert again.status_code == 409
    # The cap of one a month is reached: approval is refused, staff refuse it instead.
    capped = call(client, "post", f"/referrals/{second.pk}/approve", staff)
    assert capped.status_code == 409 and capped.json()["code"] == "monthly_cap"
    r = call(client, "post", f"/referrals/{second.pk}/refuse", staff, {"reason": "Same family"})
    assert r.status_code == 200 and r.json()["reason"] == "Refused by the store: Same family"


def test_cap_refuses_without_review(client, shop, tenant_a, make_plan, make_customer) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan, monthly_cap=1)
    code = my_code(client, customer(client, make_customer, tenant_a, email="asha@example.com"))
    for email in ("ravi@example.com", "meera@example.com"):
        token = register(client, email, code)
        deliver(client, staff, first_order(client, token, shop))
    assert release(tenant_a, days=8) == 2
    statuses = sorted(
        referral(tenant_a, e).status for e in ("ravi@example.com", "meera@example.com")
    )
    assert statuses == ["refused", "rewarded"]
    capped = next(
        referral(tenant_a, e)
        for e in ("ravi@example.com", "meera@example.com")
        if referral(tenant_a, e).status == "refused"
    )
    assert "limit of 1" in capped.reason


def test_points_rewards(client, shop, tenant_a, make_plan, make_customer) -> None:
    staff = shop["staff"]
    on(
        client,
        staff,
        tenant_a,
        make_plan,
        modules=("referrals", "loyalty"),
        friend_reward="points",
        friend_reward_value="50",
        referrer_reward="points",
        referrer_reward_value="200",
    )
    call(client, "patch", "/loyalty/settings", staff, {"first_order_bonus": 0})
    asha = customer(client, make_customer, tenant_a, email="asha@example.com")
    ravi = register(client, "ravi@example.com", my_code(client, asha))
    assert referral(tenant_a, "ravi@example.com").friend_points == 50
    loyalty = store(client, "get", "/loyalty", ravi).json()["account"]
    assert loyalty["balance"] == 50
    deliver(client, staff, first_order(client, ravi, shop))
    release(tenant_a, days=8)
    assert referral(tenant_a, "ravi@example.com").referrer_points == 200
    mine = store(client, "get", "/loyalty", asha).json()
    assert mine["account"]["balance"] == 200
    assert mine["entries"][0]["note"].startswith("A friend's first order")
    assert (
        store(client, "get", "/referrals", asha).json()["account"]["referrals"][0]["reward"]
        == "200 points"
    )


def test_permissions_and_isolation(
    client, shop, tenant_a, tenant_b, make_plan, make_customer
) -> None:
    staff = shop["staff"]
    on(client, staff, tenant_a, make_plan, review_required=True)
    code = my_code(client, customer(client, make_customer, tenant_a, email="asha@example.com"))
    enable(tenant_b, make_plan, modules=("referrals",), name="referrals-b")
    other = client.get(f"{S}/referrals/codes/{code}", HTTP_HOST=host("bravo")).json()
    assert other["valid"] is False  # codes belong to one store

    token = register(client, "ravi@example.com", code)
    deliver(client, staff, first_order(client, token, shop))
    release(tenant_a, days=8)
    ref = referral(tenant_a, "ravi@example.com")
    assert ref.status == "review"
    make_staff(tenant_a.tenant, "viewer@alpha.test", grants={"referrals.referral.view": "all"})
    viewer = token_for(client, "viewer@alpha.test")
    assert call(client, "get", "/referrals", viewer).status_code == 200
    assert call(client, "post", f"/referrals/{ref.pk}/approve", viewer).status_code == 403
    assert call(client, "get", "/referrals/settings", viewer).status_code == 403
    # The other store's staff cannot see or decide this store's referrals.
    bravo = token_for(client, "owner@bravo.test", slug="bravo")
    r = call(client, "get", "/referrals", bravo, slug="bravo")
    assert r.status_code == 200 and r.json()["results"] == []
    r = call(client, "post", f"/referrals/{ref.pk}/approve", bravo, slug="bravo")
    assert r.status_code == 404

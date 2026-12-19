"""Referrals (Phase 14, module ``referrals``).

Flow:

1. A customer's code (8 characters, created on first use) is shared as ``/r/<code>``; the
   storefront keeps it in a 30-day cookie, and it can also be typed at sign-up.
2. Sign-up with a code records a ``Referral``. Same email (ignoring +tags, and dots for Gmail)
   or phone as the referrer is refused at once, with the reason kept.
3. Email verified: the friend's welcome reward (a single-use coupon for their first order, or
   loyalty points).
4. The friend's first order is delivered: checked (new customer, minimum value, not the
   referrer's phone or address), then it waits for the return window, like loyalty points.
5. Hourly task: once the window has passed, the monthly cap is checked and the referrer is
   rewarded (or the referral waits for staff review, if the store wants that).

A refund or cancel before the reward that takes the order below the minimum refuses it.
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.referrals.models import Referral, ReferralCode, ReferralSettings, Reward

log = logging.getLogger(__name__)

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
COOKIE = "ref"
R = Referral.Status
CENT = Decimal("0.01")


class ReferralError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("referrals")


def _loyalty_on() -> bool:
    from apps.loyalty.services import enabled as loyalty_enabled

    return loyalty_enabled()


# --- settings --------------------------------------------------------------------------------


def get_settings() -> ReferralSettings:
    s = ReferralSettings.objects.first()
    if s is None:
        try:
            with transaction.atomic():
                s = ReferralSettings.objects.create()
        except IntegrityError:
            s = ReferralSettings.objects.get()
    return s


def public_settings(s: ReferralSettings) -> dict[str, Any]:
    return {
        "friend_reward": s.friend_reward,
        "friend_reward_value": s.friend_reward_value,
        "friend_min_order": s.friend_min_order,
        "referrer_reward": s.referrer_reward,
        "referrer_reward_value": s.referrer_reward_value,
        "min_order_value": s.min_order_value,
        "monthly_cap": s.monthly_cap,
        "review_required": s.review_required,
        "coupon_days": s.coupon_days,
    }


def _dec(raw: Any, field: str, errors: dict[str, str], high: Decimal) -> Decimal | None:
    try:
        value = Decimal(str(raw)).quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        errors[field] = "Enter a number."
        return None
    if isinstance(raw, bool) or not value.is_finite() or value < 0 or value > high:
        errors[field] = f"Use a value from 0 to {high:,.0f}."
        return None
    return value


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> ReferralSettings:
    s = ReferralSettings.objects.select_for_update().get(pk=get_settings().pk)
    errors: dict[str, str] = {}
    for field in ("friend_reward", "referrer_reward"):
        if field in data:
            if data[field] not in Reward.values:
                errors[field] = "Choose a reward."
            else:
                setattr(s, field, data[field])
    for field, high in (
        ("friend_reward_value", Decimal("100000")),
        ("referrer_reward_value", Decimal("100000")),
        ("friend_min_order", Decimal("1000000")),
        ("min_order_value", Decimal("1000000")),
    ):
        if field in data:
            value = _dec(data[field], field, errors, high)
            if value is not None:
                setattr(s, field, value)
    for field, low, high in (("monthly_cap", 1, 1000), ("coupon_days", 7, 365)):
        if field in data:
            raw = data[field]
            try:
                value = int(str(raw)) if not isinstance(raw, bool) else -1
            except (TypeError, ValueError):
                value = -1
            if not low <= value <= high:
                errors[field] = f"Use a whole number from {low} to {high}."
            else:
                setattr(s, field, value)
    if "review_required" in data:
        if not isinstance(data["review_required"], bool):
            errors["review_required"] = "Must be true or false."
        else:
            s.review_required = data["review_required"]
    for kind, value in (("friend", s.friend_reward), ("referrer", s.referrer_reward)):
        amount = getattr(s, f"{kind}_reward_value")
        if (
            value == Reward.PERCENT
            and not (0 < amount <= 100)
            and f"{kind}_reward_value" not in errors
        ):
            errors[f"{kind}_reward_value"] = "A percent from 1 to 100."
        elif value in (Reward.AMOUNT, Reward.POINTS) and amount <= 0:
            errors.setdefault(f"{kind}_reward_value", "Enter more than 0.")
        if value == Reward.POINTS and amount != amount.to_integral():
            errors.setdefault(f"{kind}_reward_value", "Points are whole numbers.")
        if value == Reward.POINTS and not _loyalty_on():
            errors.setdefault(
                f"{kind}_reward", "Turn on the Loyalty points module to reward with points."
            )
    if errors:
        raise ReferralError("invalid", "Check the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "referrals.settings_updated",
        actor=actor,
        target=s,
        changes={k: str(v) for k, v in public_settings(s).items()},
    )
    return s


def reward_text(kind: str, value: Decimal, min_order: Decimal | None = None) -> str:
    if kind == Reward.PERCENT:
        text = f"{value.normalize():f}% off"
    elif kind == Reward.AMOUNT:
        text = f"₹{value:,.0f} off" if value == value.to_integral() else f"₹{value:,.2f} off"
    elif kind == Reward.POINTS:
        return f"{int(value)} loyalty points"
    else:
        return ""
    if min_order:
        text += f" an order of ₹{min_order:,.0f} or more"
    return text


def friend_offer(s: ReferralSettings) -> str:
    """What an invited friend gets, e.g. "10% off your first order of ₹500 or more"."""
    if s.friend_reward == Reward.POINTS:
        return reward_text(s.friend_reward, s.friend_reward_value)
    if s.friend_reward in (Reward.PERCENT, Reward.AMOUNT):
        base = reward_text(s.friend_reward, s.friend_reward_value)
        tail = f" of ₹{s.friend_min_order:,.0f} or more" if s.friend_min_order else ""
        return f"{base} your first order{tail}"
    return ""


# --- codes -----------------------------------------------------------------------------------


def code_for(customer: User) -> ReferralCode:
    rc = ReferralCode.objects.filter(customer=customer).first()
    if rc is not None:
        return rc
    for _ in range(10):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        try:
            with transaction.atomic():
                return ReferralCode.objects.create(customer=customer, code=code)
        except IntegrityError:
            rc = ReferralCode.objects.filter(customer=customer).first()
            if rc is not None:
                return rc
    raise ReferralError("try_again", "Could not create a code. Try again.", 409)  # pragma: no cover


def normalize_code(raw: Any) -> str:
    code = re.sub(r"[\s-]", "", raw.upper()) if isinstance(raw, str) else ""
    return code if len(code) == CODE_LENGTH and all(c in ALPHABET for c in code) else ""


def find_code(raw: Any) -> ReferralCode | None:
    code = normalize_code(raw)
    if not code:
        return None
    return (
        ReferralCode.objects.select_related("customer")
        .filter(code=code, customer__status=User.Status.ACTIVE)
        .first()
    )


# --- fraud checks ----------------------------------------------------------------------------


def _email_key(email: str) -> str:
    local, _, domain = (email or "").lower().partition("@")
    local = local.split("+", 1)[0]
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def _phone_key(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 10 else ""


def _address_key(a: dict[str, Any] | Any) -> str:
    get = a.get if isinstance(a, dict) else lambda k, d="": getattr(a, k, d)
    line = re.sub(r"[^a-z0-9]", "", str(get("line1", "") or "").lower())
    pin = re.sub(r"\D", "", str(get("postal_code", "") or ""))
    return f"{line}|{pin}" if line and pin else ""


def _referrer_addresses(referrer: User) -> set[str]:
    from apps.customers.models import Address
    from apps.orders.models import Order

    keys = {_address_key(a) for a in Address.objects.filter(customer=referrer)}
    for addr in Order.objects.filter(customer=referrer).values_list("shipping_address", flat=True)[
        :200
    ]:
        keys.add(_address_key(addr or {}))
    keys.discard("")
    return keys


def _refuse(ref: Referral, reason: str, actor: User | None = None) -> Referral:
    ref.status, ref.reason = R.REFUSED, reason[:200]
    if actor is not None:
        ref.decided_by_id = actor.pk
    ref.save(update_fields=["status", "reason", "decided_by_id", "updated_at"])
    audit.record(
        "referrals.refused",
        actor=actor,
        target=ref,
        changes={"reason": ref.reason, "referrer": str(ref.referrer_id)},
    )
    return ref


# --- sign-up and the friend's reward ----------------------------------------------------------


def on_signup(friend: User, raw_code: Any) -> Referral | None:
    """A new customer signed up with a referral code (typed, or from the link's cookie)."""
    if not enabled() or friend.principal_type != PrincipalType.CUSTOMER:
        return None
    rc = find_code(raw_code)
    if rc is None:
        return None
    referrer = rc.customer
    try:
        with transaction.atomic():
            ref = Referral.objects.create(referrer=referrer, friend=friend, code=rc.code)
    except IntegrityError:
        return None  # one referral per friend
    if referrer.pk == friend.pk:
        return _refuse(ref, "The same account as the referrer.")
    if _email_key(referrer.email) == _email_key(friend.email):
        return _refuse(ref, "The same email address as the referrer.")
    if _phone_key(friend.phone) and _phone_key(friend.phone) == _phone_key(referrer.phone):
        return _refuse(ref, "The same phone number as the referrer.")
    audit.record("referrals.signed_up", target=ref, changes={"referrer": str(referrer.pk)})
    return ref


def _new_coupon(
    customer: User,
    kind: str,
    value: Decimal,
    s: ReferralSettings,
    *,
    name: str,
    first_order: bool,
    min_subtotal: Decimal | None,
) -> Any:
    from apps.promotions.models import Coupon

    for _ in range(10):
        code = "REF" + "".join(secrets.choice(ALPHABET) for _ in range(8))
        try:
            with transaction.atomic():
                return Coupon.objects.create(
                    code=code,
                    name=name,
                    description=f"For {customer.email}",
                    kind=Coupon.Kind.PERCENTAGE if kind == Reward.PERCENT else Coupon.Kind.FIXED,
                    value=value,
                    customer_ids=[customer.pk],
                    first_order_only=first_order,
                    min_subtotal=min_subtotal or None,
                    usage_limit=1,
                    per_customer_limit=1,
                    ends_at=timezone.now() + timedelta(days=s.coupon_days),
                    auto_apply=True,  # applied by itself at checkout, for this customer only
                    is_active=True,
                )
        except IntegrityError:
            continue
    raise ReferralError("try_again", "Could not create a coupon.", 409)  # pragma: no cover


def _points(customer: User, points: int, note: str, reason: str) -> int:
    from apps.loyalty.services import grant_bonus

    entry = grant_bonus(customer, points, note, reason)
    return entry.points if entry is not None else 0


@transaction.atomic
def on_email_verified(friend: User) -> None:
    """The friend's welcome reward, once, after their email is verified."""
    if not enabled():
        return
    ref = Referral.objects.select_for_update().filter(friend=friend).first()
    if ref is None or ref.status == R.REFUSED or ref.friend_rewarded_at is not None:
        return
    s = get_settings()
    value = s.friend_reward_value
    if s.friend_reward in (Reward.PERCENT, Reward.AMOUNT) and value > 0:
        ref.friend_coupon = _new_coupon(
            friend,
            s.friend_reward,
            value,
            s,
            name="Referral welcome",
            first_order=True,
            min_subtotal=s.friend_min_order,
        )
    elif s.friend_reward == Reward.POINTS and value > 0 and _loyalty_on():
        ref.friend_points = _points(friend, int(value), "Welcome: invited by a friend", "referred")
    ref.friend_rewarded_at = timezone.now()
    ref.save(update_fields=["friend_coupon", "friend_points", "friend_rewarded_at", "updated_at"])


# --- the friend's first order ----------------------------------------------------------------


def _order_value(order: Any) -> Decimal:
    """The friend's items (before discounts, so their own welcome coupon does not count against
    them), less the share cancelled or refunded."""
    items = order.subtotal
    if items <= 0 or order.total <= 0:
        return Decimal("0.00")
    kept = order.total - order.cancelled_total - order.refunded_total
    return max(Decimal("0.00"), (items * min(Decimal("1"), kept / order.total)).quantize(CENT))


def _window_end(order: Any) -> Any:
    from apps.orders.services import checkout_settings

    return (order.delivered_at or timezone.now()) + timedelta(
        days=checkout_settings().return_window_days
    )


@transaction.atomic
def on_delivered(order: Any) -> None:
    from apps.orders.models import Order

    if not enabled() or order.customer_id is None:
        return
    if order.channel in (Order.Channel.EXCHANGE, Order.Channel.GIFT_CARD):
        return
    ref = (
        Referral.objects.select_for_update(of=("self",))
        .select_related("referrer")
        .filter(friend_id=order.customer_id, status=R.PENDING)
        .first()
    )
    if ref is None:
        return
    s = get_settings()
    ref.order = order
    ref.save(update_fields=["order", "updated_at"])
    earlier = (
        Order.objects.filter(customer_id=order.customer_id, created_at__lt=order.created_at)
        .exclude(status__in=[Order.Status.CANCELLED, Order.Status.PENDING_PAYMENT])
        .exclude(channel=Order.Channel.GIFT_CARD)
        .exists()
    )
    if earlier:
        _refuse(ref, "Not a new customer: they had ordered before.")
        return
    if _order_value(order) < s.min_order_value:
        _refuse(ref, f"The first order was under the ₹{s.min_order_value:,.0f} minimum.")
        return
    if _phone_key(order.phone) and _phone_key(order.phone) == _phone_key(ref.referrer.phone):
        _refuse(ref, "The order used the referrer's phone number.")
        return
    if _address_key(order.shipping_address or {}) in _referrer_addresses(ref.referrer):
        _refuse(ref, "The order was sent to the referrer's address.")
        return
    ref.status, ref.available_at = R.QUALIFYING, _window_end(order)
    ref.save(update_fields=["status", "available_at", "updated_at"])


@transaction.atomic
def on_order_changed(order: Any) -> None:
    """A cancel or refund: before the reward, the order must still reach the minimum."""
    if not enabled():
        return
    ref = (
        Referral.objects.select_for_update()
        .filter(order=order, status__in=[R.QUALIFYING, R.REVIEW])
        .first()
    )
    if ref is None:
        return
    from apps.orders.models import Order

    s = get_settings()
    if order.status == Order.Status.CANCELLED or _order_value(order) < s.min_order_value:
        _refuse(ref, "The friend's order was returned or refunded.")


def on_order_event(order: Any, event: Any) -> None:
    from apps.orders.models import Order

    to = getattr(event, "to_status", "")
    if to == Order.Status.DELIVERED:
        on_delivered(order)
    elif to == Order.Status.CANCELLED:
        on_order_changed(order)


# --- rewarding the referrer ------------------------------------------------------------------


def _this_month(referrer: User, now: Any) -> int:
    """Rewards this calendar month. Takes the referrer's code row lock first, so two rewards
    for one referrer cannot both pass the cap."""
    list(ReferralCode.objects.select_for_update().filter(customer=referrer))
    start = timezone.localtime(now).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return Referral.objects.filter(
        referrer=referrer, status=R.REWARDED, rewarded_at__gte=start
    ).count()


def _reward(ref: Referral, s: ReferralSettings, now: Any, actor: User | None = None) -> Referral:
    """Give the referrer their reward. Caller holds the referral's row lock."""
    value = s.referrer_reward_value
    referrer = ref.referrer
    if s.referrer_reward in (Reward.PERCENT, Reward.AMOUNT) and value > 0:
        ref.referrer_coupon = _new_coupon(
            referrer,
            s.referrer_reward,
            value,
            s,
            name="Referral reward",
            first_order=False,
            min_subtotal=None,
        )
    elif s.referrer_reward == Reward.POINTS and value > 0:
        if not _loyalty_on():
            ref.status, ref.reason = R.REVIEW, "Loyalty points are off: turn them on, then approve."
            ref.save(update_fields=["status", "reason", "updated_at"])
            return ref
        ref.referrer_points = _points(
            referrer,
            int(value),
            f"A friend's first order ({ref.order.number if ref.order else ''})",
            "referral",
        )
    ref.status, ref.reason, ref.rewarded_at = R.REWARDED, "", now
    if actor is not None:
        ref.decided_by_id = actor.pk
    ref.save()
    audit.record(
        "referrals.rewarded",
        actor=actor,
        target=ref,
        changes={"referrer": str(referrer.pk), "reward": s.referrer_reward},
    )
    _email_reward(ref, s)
    return ref


def _email_reward(ref: Referral, s: ReferralSettings) -> None:
    """Email the referrer after commit, from a task (it runs in the store's context)."""
    from apps.referrals.tasks import send_referral_reward_email

    if not ref.referrer.email or (ref.referrer_coupon_id is None and not ref.referrer_points):
        return
    tenant_id, referral_id = str(ref.tenant_id), str(ref.pk)
    transaction.on_commit(
        lambda: send_referral_reward_email.delay(tenant_id=tenant_id, referral_id=referral_id)
    )


def send_reward_email(tenant: Any, referral_id: Any) -> bool:
    from django.conf import settings as dj
    from django.template.loader import render_to_string

    from apps.gift_cards.tasks import _domain
    from apps.notifications.mail import send_store_mail
    from apps.promotions.models import Coupon

    ref = (
        Referral.objects.select_related("referrer", "referrer_coupon")
        .filter(pk=referral_id, status=R.REWARDED)
        .first()
    )
    if ref is None or not ref.referrer.email:
        return False
    coupon = ref.referrer_coupon
    if coupon is not None:
        kind = Reward.PERCENT if coupon.kind == Coupon.Kind.PERCENTAGE else Reward.AMOUNT
        reward = reward_text(kind, coupon.value) + " your next order"
    elif ref.referrer_points:
        reward = reward_text(Reward.POINTS, Decimal(ref.referrer_points))
    else:
        return False
    domain = _domain(tenant)
    body = render_to_string(
        "referrals/reward.txt",
        {
            "customer": ref.referrer,
            "store": tenant.name,
            "reward": reward,
            "code": coupon.code if coupon is not None else "",
            "ends": coupon.ends_at if coupon is not None else None,
            "link": f"{dj.PUBLIC_URL_SCHEME}://{domain}/account" if domain else "",
        },
    )
    send_store_mail(f"Your reward from {tenant.name}", body, [ref.referrer.email])
    return True


def _locked(pk: Any) -> Referral:
    return (
        Referral.objects.select_for_update(of=("self",))
        .select_related("referrer", "order")
        .get(pk=pk)
    )


def release_due(now: Any = None) -> int:
    """Hourly: referrals whose friend's return window has passed are rewarded (or sent to
    review, or refused at the monthly cap)."""
    if not enabled():
        return 0
    now = now or timezone.now()
    s = get_settings()
    done = 0
    for pk in Referral.objects.filter(status=R.QUALIFYING, available_at__lte=now).values_list(
        "pk", flat=True
    )[:500]:
        with transaction.atomic():
            ref = _locked(pk)
            if ref.status != R.QUALIFYING:
                continue
            if ref.order is not None and _order_value(ref.order) < s.min_order_value:
                _refuse(ref, "The friend's order was returned or refunded.")
                continue
            if _this_month(ref.referrer, now) >= s.monthly_cap:
                _refuse(ref, f"The referrer reached the limit of {s.monthly_cap} rewards a month.")
                done += 1
                continue
            if s.review_required:
                ref.status = R.REVIEW
                ref.save(update_fields=["status", "updated_at"])
            else:
                _reward(ref, s, now)
            done += 1
    return done


@transaction.atomic
def approve(actor: User, ref: Referral) -> Referral:
    ref = _locked(ref.pk)
    if ref.status != R.REVIEW:
        raise ReferralError("bad_status", "Only referrals waiting for review can be approved.", 409)
    s = get_settings()
    now = timezone.now()
    if _this_month(ref.referrer, now) >= s.monthly_cap:
        raise ReferralError(
            "monthly_cap", f"The referrer has reached the limit of {s.monthly_cap} a month.", 409
        )
    return _reward(ref, s, now, actor)


@transaction.atomic
def refuse(actor: User, ref: Referral, reason: Any) -> Referral:
    ref = Referral.objects.select_for_update().get(pk=ref.pk)
    if ref.status in (R.REWARDED, R.REFUSED):
        raise ReferralError("bad_status", "This referral is already decided.", 409)
    text = (reason if isinstance(reason, str) else "").strip()[:200]
    if not text:
        raise ReferralError("invalid", "Give a reason.", 400, {"reason": "Give a reason."})
    return _refuse(ref, f"Refused by the store: {text}", actor)


# --- reading ---------------------------------------------------------------------------------


def referrals(status: str = "") -> Any:
    qs = Referral.objects.select_related("referrer", "friend", "order")
    if status in R.values:
        qs = qs.filter(status=status)
    return qs.order_by("-created_at")


def counts() -> dict[str, int]:
    rows = dict(Referral.objects.values_list("status").annotate(n=Count("id")))
    return {status: rows.get(status, 0) for status in R.values}


def top_referrers(limit: int = 10) -> list[dict[str, Any]]:
    rows = (
        Referral.objects.values("referrer_id", "referrer__email", "referrer__first_name")
        .annotate(
            rewarded=Count("id", filter=Q(status=R.REWARDED)),
            waiting=Count("id", filter=Q(status__in=[R.PENDING, R.QUALIFYING, R.REVIEW])),
            refused=Count("id", filter=Q(status=R.REFUSED)),
        )
        .order_by("-rewarded", "-waiting")[:limit]
    )
    return [
        {
            "customer_id": r["referrer_id"],
            "email": r["referrer__email"],
            "name": r["referrer__first_name"] or "",
            "rewarded": r["rewarded"],
            "waiting": r["waiting"],
            "refused": r["refused"],
        }
        for r in rows
    ]

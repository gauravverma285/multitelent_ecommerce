"""Loyalty points (Phase 14, module ``loyalty``).

Rules:

* Points are earned on what the customer paid for items (after coupons and points, without
  shipping), after cancelled lines and refunds. They are **pending** from delivery until the
  store's return window has passed, then **posted** to the balance by a beat task.
* A first-order bonus follows the same path; a sign-up bonus is posted at once.
* A refund before posting shrinks (or cancels) the pending points; after posting it takes back the
  difference, never below zero (the shortfall is noted, never charged).
* Posted points form lots with an expiry. Spending, expiry and take-backs use the oldest lots
  first, so ``balance`` always equals the sum of the lots' ``remaining``.

Every balance change takes the account's row lock (``select_for_update``) inside a transaction;
the database also refuses a negative balance.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.loyalty.models import LoyaltyAccount, LoyaltySettings, PointsEntry

log = logging.getLogger(__name__)

E = PointsEntry
CENT = Decimal("0.01")
EXPIRY_NOTICE_DAYS = 14
MAX_ADJUST = 1_000_000


class LoyaltyError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("loyalty")


# --- settings --------------------------------------------------------------------------------


def get_settings() -> LoyaltySettings:
    s = LoyaltySettings.objects.first()
    if s is None:
        try:
            with transaction.atomic():
                s = LoyaltySettings.objects.create()
        except IntegrityError:
            s = LoyaltySettings.objects.get()
    return s


def public_settings(s: LoyaltySettings) -> dict[str, Any]:
    return {
        "points_per_100": str(s.points_per_100),
        "first_order_bonus": s.first_order_bonus,
        "signup_bonus": s.signup_bonus,
        "point_value": str(s.point_value),
        "min_redeem_points": s.min_redeem_points,
        "max_redeem_percent": s.max_redeem_percent,
        "expiry_months": s.expiry_months,
    }


def _decimal(raw: Any, field: str, errors: dict[str, str], low: Decimal, high: Decimal) -> Any:
    try:
        value = Decimal(str(raw)).quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        errors[field] = "Enter a number."
        return None
    if not value.is_finite() or value < low or value > high:
        errors[field] = f"Use a value from {low} to {high}."
        return None
    return value


def _int(raw: Any, field: str, errors: dict[str, str], low: int, high: int) -> Any:
    if isinstance(raw, bool):
        errors[field] = "Enter a whole number."
        return None
    try:
        value = int(str(raw))
    except (ValueError, TypeError):
        errors[field] = "Enter a whole number."
        return None
    if value < low or value > high:
        errors[field] = f"Use a whole number from {low} to {high}."
        return None
    return value


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> LoyaltySettings:
    s = get_settings()
    s = LoyaltySettings.objects.select_for_update().get(pk=s.pk)
    errors: dict[str, str] = {}
    changes: dict[str, Any] = {}
    decimals = {
        "points_per_100": (Decimal("0"), Decimal("1000")),
        "point_value": (Decimal("0.01"), Decimal("1000")),
    }
    ints = {
        "first_order_bonus": (0, 100_000),
        "signup_bonus": (0, 100_000),
        "min_redeem_points": (1, 1_000_000),
        "max_redeem_percent": (1, 100),
        "expiry_months": (0, 120),
    }
    for field, (low, high) in decimals.items():
        if field in data:
            value = _decimal(data[field], field, errors, low, high)
            if value is not None:
                changes[field] = value
    for field, (ilow, ihigh) in ints.items():
        if field in data:
            value = _int(data[field], field, errors, ilow, ihigh)
            if value is not None:
                changes[field] = value
    if errors:
        raise LoyaltyError("invalid", "Check the highlighted fields.", 400, errors)
    for field, value in changes.items():
        setattr(s, field, value)
    s.save()
    audit.record(
        "loyalty.settings_updated",
        actor=actor,
        target=s,
        changes={k: str(v) for k, v in changes.items()},
    )
    return s


# --- accounts and lots ---------------------------------------------------------------------


def account_for(customer: User, *, lock: bool = False) -> LoyaltyAccount:
    """The customer's account (created on first use). ``lock`` takes its row lock; call it
    inside a transaction."""
    account = LoyaltyAccount.objects.filter(customer=customer).first()
    if account is None:
        try:
            with transaction.atomic():
                account = LoyaltyAccount.objects.create(customer=customer)
        except IntegrityError:
            account = LoyaltyAccount.objects.get(customer=customer)
    if lock:
        account = LoyaltyAccount.objects.select_for_update().get(pk=account.pk)
    return account


def _expiry(s: LoyaltySettings, now: Any) -> Any:
    if not s.expiry_months:
        return None
    return now + timedelta(days=round(s.expiry_months * 30.44))


def _lots(account: LoyaltyAccount):  # type: ignore[no-untyped-def]
    """Unused posted points, oldest expiry first (points that never expire last)."""
    return (
        PointsEntry.objects.select_for_update()
        .filter(account=account, status=E.Status.POSTED, remaining__gt=0)
        .order_by(F("expires_at").asc(nulls_last=True), "created_at")
    )


def _consume(account: LoyaltyAccount, points: int, *, first: PointsEntry | None = None) -> None:
    """Take ``points`` from the lots (``first`` before the others). The caller holds the account
    lock and has checked that the balance covers it."""
    left = points
    lots = list(_lots(account))
    if first is not None:
        lots.sort(key=lambda lot: lot.pk != first.pk)
    for lot in lots:
        if left <= 0:
            break
        take = min(left, lot.remaining)
        lot.remaining -= take
        lot.save(update_fields=["remaining", "updated_at"])
        left -= take
    if left > 0:  # the balance and the lots disagree: never expected, refuse loudly
        raise LoyaltyError("ledger_mismatch", "The points balance could not be updated.", 409)


def _post(account: LoyaltyAccount, entry: PointsEntry, s: LoyaltySettings, now: Any) -> None:
    """Post a positive entry: add it to the balance as a new lot. Caller holds the lock."""
    entry.status = E.Status.POSTED
    entry.posted_at = now
    entry.remaining = entry.points
    entry.expires_at = _expiry(s, now)
    entry.save()
    account.balance += entry.points
    account.save(update_fields=["balance", "updated_at"])


# --- earning -------------------------------------------------------------------------------


def _paid_share(order: Any) -> Decimal:
    """What the customer paid for items, after cancelled lines and refunds (no shipping)."""
    items = order.subtotal - order.discount_total
    total = order.total
    if items <= 0 or total <= 0:
        return Decimal("0")
    kept = total - order.cancelled_total - order.refunded_total
    if kept <= 0:
        return Decimal("0")
    return (items * min(Decimal("1"), kept / total)).quantize(CENT)


def points_for_amount(amount: Decimal, s: LoyaltySettings) -> int:
    if amount <= 0 or s.points_per_100 <= 0:
        return 0
    return int((amount * s.points_per_100 / Decimal("100")).to_integral_value(ROUND_DOWN))


def points_for_order(order: Any, s: LoyaltySettings | None = None) -> int:
    return points_for_amount(_paid_share(order), s or get_settings())


def _earns(order: Any) -> bool:
    from apps.orders.models import Order

    return (
        order.customer_id is not None
        and order.channel not in (Order.Channel.EXCHANGE, Order.Channel.GIFT_CARD)
        and order.customer.principal_type == PrincipalType.CUSTOMER
    )


def _window_end(order: Any) -> Any:
    from apps.orders.services import checkout_settings

    start = order.delivered_at or timezone.now()
    return start + timedelta(days=checkout_settings().return_window_days)


@transaction.atomic
def earn_for_order(order: Any) -> PointsEntry | None:
    """On delivery: pending points for the order (and the first-order bonus). Once only."""
    if not enabled() or not _earns(order):
        return None
    s = get_settings()
    account = account_for(order.customer, lock=True)
    if PointsEntry.objects.filter(order=order, kind=E.Kind.EARN).exists():
        return None
    points = points_for_order(order, s)
    available_at = _window_end(order)
    entry = None
    if points > 0:
        entry = PointsEntry.objects.create(
            account=account,
            kind=E.Kind.EARN,
            status=E.Status.PENDING,
            points=points,
            order=order,
            available_at=available_at,
            note=f"Order {order.number}",
        )
        account.pending += points
    if (
        s.first_order_bonus
        and not PointsEntry.objects.filter(account=account, reason="first_order")
        .exclude(status=E.Status.CANCELLED)
        .exists()
    ):
        PointsEntry.objects.create(
            account=account,
            kind=E.Kind.BONUS,
            status=E.Status.PENDING,
            points=s.first_order_bonus,
            order=order,
            reason="first_order",
            available_at=available_at,
            note=f"First order bonus ({order.number})",
        )
        account.pending += s.first_order_bonus
    account.save(update_fields=["pending", "updated_at"])
    if available_at <= timezone.now():
        _release_account(account, timezone.now())
    return entry


def _release_account(account: LoyaltyAccount, now: Any) -> int:
    """Post the account's pending entries that are due. Caller holds the account lock."""
    s = get_settings()
    released = 0
    for entry in PointsEntry.objects.select_for_update().filter(
        account=account, status=E.Status.PENDING, available_at__lte=now
    ):
        account.pending -= entry.points
        _post(account, entry, s, now)
        released += entry.points
    account.save(update_fields=["pending", "balance", "updated_at"])
    return released


def _cancel_pending(account: LoyaltyAccount, entry: PointsEntry, note: str) -> None:
    account.pending -= entry.points
    entry.status = E.Status.CANCELLED
    entry.note = (f"{entry.note} - {note}" if entry.note else note)[:200]
    entry.save(update_fields=["status", "note", "updated_at"])
    account.save(update_fields=["pending", "updated_at"])


@transaction.atomic
def on_order_cancelled(order: Any) -> None:
    """Pending points of a cancelled order are dropped."""
    if order.customer_id is None:
        return
    account = LoyaltyAccount.objects.filter(customer_id=order.customer_id).first()
    if account is None:
        return
    account = LoyaltyAccount.objects.select_for_update().get(pk=account.pk)
    for entry in PointsEntry.objects.select_for_update().filter(
        order=order, status=E.Status.PENDING, kind__in=[E.Kind.EARN, E.Kind.BONUS]
    ):
        _cancel_pending(account, entry, "order cancelled")
    _restore_spent(account, order, Decimal("1"))


@transaction.atomic
def on_refund(order: Any) -> None:
    """Points follow what is still paid: shrink pending points, or take back posted ones."""
    if order.customer_id is None:
        return
    account = LoyaltyAccount.objects.filter(customer_id=order.customer_id).first()
    if account is None:
        return
    account = LoyaltyAccount.objects.select_for_update().get(pk=account.pk)
    s = get_settings()
    order.refresh_from_db()
    target = points_for_order(order, s)
    fully = _paid_share(order) <= 0
    for entry in PointsEntry.objects.select_for_update().filter(
        order=order, kind__in=[E.Kind.EARN, E.Kind.BONUS]
    ):
        if entry.status == E.Status.CANCELLED:
            continue
        if entry.kind == E.Kind.BONUS and not fully:
            continue  # the bonus stays while any part of the order is kept
        keep = target if entry.kind == E.Kind.EARN else 0
        if entry.status == E.Status.PENDING:
            if keep <= 0:
                _cancel_pending(account, entry, "refunded")
            elif keep < entry.points:
                account.pending -= entry.points - keep
                entry.points = keep
                entry.save(update_fields=["points", "updated_at"])
                account.save(update_fields=["pending", "updated_at"])
            continue
        owed = entry.points - entry.reversed_points - keep
        if owed <= 0:
            continue
        take = min(owed, account.balance)
        entry.reversed_points += owed
        entry.save(update_fields=["reversed_points", "updated_at"])
        if take > 0:
            _consume(account, take, first=entry)
            account.balance -= take
            account.save(update_fields=["balance", "updated_at"])
        note = f"Refund on order {order.number}"
        if take < owed:
            note += f" ({owed - take} points already spent, not taken back)"
        PointsEntry.objects.create(
            account=account, kind=E.Kind.REVERSE, points=-take, order=order, note=note[:200]
        )
    if order.points_redeemed and order.total > 0:
        back = (order.refunded_total + order.cancelled_total) / order.total
        _restore_spent(account, order, min(Decimal("1"), back))


def on_order_event(order: Any, event: Any) -> None:
    """Called for every order timeline event (``orders.services._event``)."""
    from apps.orders.models import Order

    to = getattr(event, "to_status", "")
    if to == Order.Status.DELIVERED:
        earn_for_order(order)
    elif to == Order.Status.CANCELLED:
        on_order_cancelled(order)


@transaction.atomic
def signup_bonus(customer: User) -> PointsEntry | None:
    if not enabled() or customer.principal_type != PrincipalType.CUSTOMER:
        return None
    s = get_settings()
    if not s.signup_bonus:
        return None
    account = account_for(customer, lock=True)
    if PointsEntry.objects.filter(account=account, reason="signup").exists():
        return None
    entry = PointsEntry(
        account=account,
        kind=E.Kind.BONUS,
        points=s.signup_bonus,
        reason="signup",
        note="Welcome bonus",
    )
    _post(account, entry, s, timezone.now())
    return entry


@transaction.atomic
def grant_bonus(customer: User, points: int, note: str, reason: str) -> PointsEntry | None:
    """A bonus from another module (referrals). None if loyalty is off."""
    if not enabled() or points <= 0 or customer.principal_type != PrincipalType.CUSTOMER:
        return None
    s = get_settings()
    account = account_for(customer, lock=True)
    entry = PointsEntry(
        account=account, kind=E.Kind.BONUS, points=points, reason=reason[:20], note=note[:200]
    )
    _post(account, entry, s, timezone.now())
    return entry


# --- staff adjustments ---------------------------------------------------------------------


@transaction.atomic
def adjust(actor: User, customer: User, points: Any, note: Any) -> PointsEntry:
    errors: dict[str, str] = {}
    value = _int(points, "points", errors, -MAX_ADJUST, MAX_ADJUST)
    text = str(note or "").strip()[:200]
    if value == 0:
        errors["points"] = "Enter a number of points other than 0."
    if not text:
        errors["note"] = "Give a reason; the customer sees it in their history."
    if errors:
        raise LoyaltyError("invalid", "Check the highlighted fields.", 400, errors)
    account = account_for(customer, lock=True)
    if value < 0 and account.balance < -value:
        raise LoyaltyError(
            "insufficient_points",
            f"The customer has only {account.balance} points.",
            409,
            {"points": f"At most {account.balance}."},
        )
    entry = PointsEntry(
        account=account, kind=E.Kind.ADJUST, points=value, note=text, created_by_id=actor.pk
    )
    if value > 0:
        _post(account, entry, get_settings(), timezone.now())
    else:
        _consume(account, -value)
        entry.posted_at = timezone.now()
        entry.save()
        account.balance += value
        account.save(update_fields=["balance", "updated_at"])
    audit.record(
        "loyalty.points_adjusted",
        actor=actor,
        target=customer,
        changes={"points": value, "note": text},
    )
    return entry


# --- beat tasks (per tenant) --------------------------------------------------------------


def release_due(now: Any = None) -> int:
    """Post pending points whose return window has passed. Returns the points posted."""
    now = now or timezone.now()
    total = 0
    ids = (
        PointsEntry.objects.filter(status=E.Status.PENDING, available_at__lte=now)
        .values_list("account_id", flat=True)
        .distinct()
    )
    for account_id in list(ids)[:2000]:
        with transaction.atomic():
            account = LoyaltyAccount.objects.select_for_update().get(pk=account_id)
            total += _release_account(account, now)
    return total


def expire_due(now: Any = None) -> int:
    """Expire unused points past their date. Returns the points expired."""
    now = now or timezone.now()
    total = 0
    ids = (
        PointsEntry.objects.filter(status=E.Status.POSTED, remaining__gt=0, expires_at__lte=now)
        .values_list("account_id", flat=True)
        .distinct()
    )
    for account_id in list(ids)[:2000]:
        with transaction.atomic():
            account = LoyaltyAccount.objects.select_for_update().get(pk=account_id)
            lots = list(
                PointsEntry.objects.select_for_update().filter(
                    account=account, status=E.Status.POSTED, remaining__gt=0, expires_at__lte=now
                )
            )
            points = sum(lot.remaining for lot in lots)
            if points <= 0:
                continue
            for lot in lots:
                lot.remaining = 0
                lot.save(update_fields=["remaining", "updated_at"])
            account.balance -= points
            account.save(update_fields=["balance", "updated_at"])
            PointsEntry.objects.create(
                account=account,
                kind=E.Kind.EXPIRE,
                points=-points,
                posted_at=now,
                note="Points expired",
            )
            total += points
    return total


def notify_expiring(tenant: Any, domain: str | None, now: Any = None) -> int:
    """Email customers whose points expire within 14 days (once per lot), unless they opted
    out of marketing email. Returns the emails sent."""
    from django.conf import settings as dj
    from django.template.loader import render_to_string

    from apps.notifications.mail import send_store_mail
    from apps.promotions.models import MarketingOptOut

    now = now or timezone.now()
    soon = now + timedelta(days=EXPIRY_NOTICE_DAYS)
    lots = PointsEntry.objects.filter(
        status=E.Status.POSTED,
        remaining__gt=0,
        expires_at__gt=now,
        expires_at__lte=soon,
        expiry_notified_at__isnull=True,
    )
    opted_out = MarketingOptOut.objects.values("customer")
    sent = 0
    for account in (
        LoyaltyAccount.objects.filter(pk__in=lots.values("account_id"))
        .exclude(customer__in=opted_out)
        .filter(customer__status=User.Status.ACTIVE)
        .select_related("customer")[:500]
    ):
        mine = lots.filter(account=account)
        points = mine.aggregate(n=Sum("remaining"))["n"] or 0
        first = mine.order_by("expires_at").values_list("expires_at", flat=True).first()
        if points <= 0 or first is None:
            continue
        base = f"{dj.PUBLIC_URL_SCHEME}://{domain}" if domain else ""
        send_store_mail(
            f"{points} points expire soon at {tenant.name}",
            render_to_string(
                "loyalty/points_expiring.txt",
                {
                    "customer": account.customer,
                    "store": tenant.name,
                    "points": points,
                    "date": timezone.localtime(first).date(),
                    "account_link": f"{base}/account" if base else "",
                },
            ),
            [account.customer.email],
        )
        mine.update(expiry_notified_at=now)
        sent += 1
    return sent


# --- reading -------------------------------------------------------------------------------


@dataclass
class Summary:
    balance: int
    pending: int
    value: Decimal
    next_expiry_points: int
    next_expiry_at: Any


def summary(customer: User) -> Summary:
    s = get_settings()
    account = LoyaltyAccount.objects.filter(customer=customer).first()
    if account is None:
        return Summary(0, 0, Decimal("0.00"), 0, None)
    nxt = (
        PointsEntry.objects.filter(
            account=account,
            status=E.Status.POSTED,
            remaining__gt=0,
            expires_at__isnull=False,
        )
        .order_by("expires_at")
        .values_list("expires_at", flat=True)
        .first()
    )
    nxt_points = 0
    if nxt is not None:
        nxt_points = (
            PointsEntry.objects.filter(
                account=account,
                status=E.Status.POSTED,
                remaining__gt=0,
                expires_at__lte=nxt + timedelta(days=1),
            ).aggregate(n=Sum("remaining"))["n"]
            or 0
        )
    return Summary(
        account.balance,
        account.pending,
        (Decimal(account.balance) * s.point_value).quantize(CENT),
        nxt_points,
        nxt,
    )


def history(customer: User, limit: int = 100):  # type: ignore[no-untyped-def]
    return (
        PointsEntry.objects.filter(account__customer=customer)
        .select_related("order")
        .order_by("-created_at")[:limit]
    )


def accounts(search: str = ""):  # type: ignore[no-untyped-def]
    qs = LoyaltyAccount.objects.select_related("customer").order_by("-balance", "-updated_at")
    term = search.strip()
    if term:
        qs = qs.filter(
            Q(customer__email__icontains=term)
            | Q(customer__first_name__icontains=term)
            | Q(customer__last_name__icontains=term)
            | Q(customer__phone__icontains=term)
        )
    return qs


def totals() -> dict[str, int]:
    agg = LoyaltyAccount.objects.aggregate(balance=Sum("balance"), pending=Sum("pending"))
    return {"balance": agg["balance"] or 0, "pending": agg["pending"] or 0}


# --- spending points at checkout (step 2) ----------------------------------------------------


@dataclass
class Quote:
    balance: int
    points: int  # the points this order can use now (0 when it cannot)
    value: Decimal  # what they take off the price
    min_points: int
    problem: str


def quote(
    customer: User | None, items_amount: Decimal, most: Decimal | None = None
) -> Quote | None:
    """What the customer's points can pay on ``items_amount`` (items after coupons): the whole
    balance up to the store's percent limit (and at most ``most``), in whole points. None when
    loyalty is off or the shopper is a guest."""
    if customer is None or not enabled():
        return None
    s = get_settings()
    account = LoyaltyAccount.objects.filter(customer=customer).first()
    balance = account.balance if account else 0
    cap_value = (max(items_amount, Decimal("0")) * s.max_redeem_percent / Decimal("100")).quantize(
        CENT, rounding=ROUND_DOWN
    )
    if most is not None:
        cap_value = max(Decimal("0"), min(cap_value, most))
    cap_points = int((cap_value / s.point_value).to_integral_value(ROUND_DOWN))
    points = max(0, min(balance, cap_points))
    problem = ""
    if balance < s.min_redeem_points:
        problem = f"You can use points once you have {s.min_redeem_points}."
    elif points < s.min_redeem_points:
        problem = f"This order is too small to use {s.min_redeem_points} points."
    if problem:
        points = 0
    value = min((Decimal(points) * s.point_value).quantize(CENT, rounding=ROUND_DOWN), cap_value)
    return Quote(balance, points, value, s.min_redeem_points, problem)


@transaction.atomic
def redeem(order: Any, customer: User, points: int) -> PointsEntry:
    """Spend ``points`` on ``order`` (inside checkout's transaction, under the account lock)."""
    account = account_for(customer, lock=True)
    if points <= 0 or account.balance < points:
        raise LoyaltyError(
            "points_changed",
            "Your points balance changed. Review your cart and try again.",
            409,
        )
    _consume(account, points)
    account.balance -= points
    account.save(update_fields=["balance", "updated_at"])
    return PointsEntry.objects.create(
        account=account,
        kind=E.Kind.REDEEM,
        points=-points,
        order=order,
        posted_at=timezone.now(),
        note=f"Order {order.number}",
    )


def _restore_spent(account: LoyaltyAccount, order: Any, share: Decimal) -> None:
    """Give back ``share`` of the points spent on ``order`` (cancellations and refunds), as a
    new lot. Never more than was spent, however often it is called. Caller holds the lock."""
    spent = order.points_redeemed or 0
    if spent <= 0:
        return
    target = spent if share >= 1 else int((Decimal(spent) * share).to_integral_value(ROUND_DOWN))
    given = (
        PointsEntry.objects.filter(order=order, kind=E.Kind.RESTORE).aggregate(n=Sum("points"))["n"]
        or 0
    )
    back = min(target, spent) - given
    if back <= 0:
        return
    entry = PointsEntry(
        account=account,
        kind=E.Kind.RESTORE,
        points=back,
        order=order,
        note=f"Points from order {order.number} given back",
    )
    _post(account, entry, get_settings(), timezone.now())

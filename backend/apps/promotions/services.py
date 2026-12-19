"""Coupon and promotion engine (server-side only; the client never sends amounts).

``evaluate`` prices an offer against the live cart lines; checkout calls ``redeem`` inside its
transaction, which re-checks usage limits under a row lock so two shoppers cannot both take the
last use. One offer per order: a code the shopper entered, otherwise the best automatic one."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.promotions.models import Coupon, CouponRedemption, MarketingSettings
from core.tenant_context import require_tenant_id

CENT = Decimal("0.01")
CODE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,39}$")
MAX_TARGETS = 200


class PromotionError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


@dataclass
class CartItem:
    """A priced, buyable cart line as the engine sees it."""

    key: Any  # cart line id or order line id
    product_id: Any
    category_ids: set[str]  # hex ids of the product's categories AND all their ancestors
    seller_id: Any
    unit_price: Decimal
    quantity: int

    @property
    def total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass
class Offer:
    coupon: Coupon | None = None
    discount: Decimal = Decimal("0.00")
    shipping_discount: Decimal = Decimal("0.00")
    line_discounts: dict[Any, Decimal] = field(default_factory=dict)
    problem: str = ""  # why an entered code does not apply (shown in the cart)

    @property
    def benefit(self) -> Decimal:
        return self.discount + self.shipping_discount


def category_keys(products: list[Any]) -> dict[Any, set[str]]:
    """Per product: hex ids of its categories and every ancestor (one query for all products).

    A coupon on "Kitchen" therefore also covers products filed under "Kitchen > Cookware"."""
    from apps.catalog.models import Category

    direct: dict[Any, set[Any]] = {}
    for p in products:
        ids = {p.primary_category_id} if p.primary_category_id else set()
        ids |= {link.category_id for link in p.category_links.all()}
        direct[p.pk] = ids
    wanted = set().union(*direct.values()) if direct else set()
    paths = dict(Category.objects.filter(pk__in=wanted).values_list("pk", "path")) if wanted else {}
    return {
        pid: {seg for c in ids for seg in (paths.get(c) or "").split("/") if seg}
        | {c.hex for c in ids}
        for pid, ids in direct.items()
    }


def normalise_code(raw: Any) -> str:
    return re.sub(r"\s", "", str(raw or "")).upper()[:40]


# ---------------------------------------------------------------------------
# Eligibility and pricing
# ---------------------------------------------------------------------------
def _live(c: Coupon, now: Any) -> bool:
    return (
        c.is_active
        and (c.starts_at is None or c.starts_at <= now)
        and (c.ends_at is None or c.ends_at > now)
        and (c.usage_limit is None or c.times_used < c.usage_limit)
    )


def _matches(c: Coupon, item: CartItem) -> bool:
    if c.applies_to == Coupon.AppliesTo.PRODUCTS:
        return item.product_id in set(c.product_ids)
    if c.applies_to == Coupon.AppliesTo.CATEGORIES:
        return bool(item.category_ids & {uuid.UUID(str(x)).hex for x in c.category_ids})
    if c.applies_to == Coupon.AppliesTo.SELLERS:
        return item.seller_id is not None and item.seller_id in set(c.seller_ids)
    return True


def _customer_problem(c: Coupon, customer: User | None, placing: Any = None) -> str:
    personal = c.customer_ids or c.first_order_only or c.per_customer_limit
    if personal and customer is None:
        return "Sign in to use this code."
    if customer is None:
        return ""
    if c.customer_ids and customer.pk not in set(c.customer_ids):
        return "This code is not available for your account."
    if c.first_order_only:
        from apps.orders.models import Order

        previous = Order.objects.filter(customer=customer).exclude(status=Order.Status.CANCELLED)
        if placing is not None:
            previous = previous.exclude(pk=placing.pk)  # the order being placed right now
        if previous.exists():
            return "This code is for your first order only."
    if c.per_customer_limit is not None:
        used = CouponRedemption.objects.filter(coupon=c, customer=customer).count()
        if used >= c.per_customer_limit:
            return "You have already used this code."
    return ""


def _allocate(amount: Decimal, items: list[CartItem]) -> dict[Any, Decimal]:
    """Split ``amount`` over items in proportion to their totals; the shares add up exactly."""
    total = sum((i.total for i in items), Decimal("0"))
    if amount <= 0 or total <= 0:
        return {}
    shares, given = {}, Decimal("0")
    for i in items:
        share = min(i.total, (amount * i.total / total).quantize(CENT, rounding=ROUND_HALF_UP))
        shares[i.key], given = share, given + share
    rest = amount - given  # rounding remainder (a few paise) goes to lines with room left
    for i in sorted(items, key=lambda x: x.total, reverse=True):
        if rest == 0:
            break
        step = min(rest, i.total - shares[i.key]) if rest > 0 else max(rest, -shares[i.key])
        shares[i.key] += step
        rest -= step
    return {k: v for k, v in shares.items() if v > 0}


def price_offer(
    c: Coupon,
    items: list[CartItem],
    subtotal: Decimal,
    shipping: Decimal,
    customer: User | None,
    *,
    now: Any = None,
) -> Offer:
    """Discount this coupon gives on these lines (``problem`` set when it does not apply)."""
    now = now or timezone.now()
    if not _live(c, now):
        ended = c.ends_at is not None and c.ends_at <= now
        return Offer(c, problem="This code has expired." if ended else "This code is not valid.")
    problem = _customer_problem(c, customer)
    if problem:
        return Offer(c, problem=problem)
    if c.min_subtotal is not None and subtotal < c.min_subtotal:
        return Offer(
            c, problem=f"Add items worth {c.min_subtotal - subtotal} more to use this code."
        )
    eligible = [i for i in items if _matches(c, i)]
    if not eligible:
        return Offer(c, problem="This code does not apply to the items in your cart.")
    base = sum((i.total for i in eligible), Decimal("0"))

    if c.kind == Coupon.Kind.FREE_SHIPPING:
        if shipping <= 0:
            return Offer(c, problem="Your order already ships free.")
        return Offer(c, shipping_discount=shipping)

    if c.kind == Coupon.Kind.PERCENTAGE:
        amount = base * c.value / 100
    elif c.kind == Coupon.Kind.FIXED:
        amount = min(c.value, base)
    else:  # buy X get Y: the cheapest units in each group of (X + Y) get value% off
        group = (c.buy_quantity or 1) + (c.get_quantity or 1)
        units = sorted((i.unit_price for i in eligible for _ in range(i.quantity)), reverse=True)
        free = (len(units) // group) * (c.get_quantity or 1)
        if free == 0:
            return Offer(
                c,
                problem=f"Add {group - len(units) % group} more eligible item(s) for this offer.",
            )
        amount = sum(units[-free:], Decimal("0")) * c.value / 100
    if c.max_discount is not None:
        amount = min(amount, c.max_discount)
    amount = min(base, max(Decimal("0"), amount)).quantize(CENT, rounding=ROUND_HALF_UP)
    if amount <= 0:
        return Offer(c, problem="This code gives no discount on your cart.")
    return Offer(c, discount=amount, line_discounts=_allocate(amount, eligible))


def evaluate(
    items: list[CartItem],
    subtotal: Decimal,
    shipping: Decimal,
    customer: User | None,
    code: str = "",
) -> Offer:
    """The offer for a cart: the entered code (or its problem), else the best automatic one."""
    now = timezone.now()
    if code:
        c = Coupon.objects.filter(code=normalise_code(code)).first()
        if c is None:
            return Offer(problem="This code is not valid.")
        return price_offer(c, items, subtotal, shipping, customer, now=now)
    best = Offer()
    autos = Coupon.objects.filter(auto_apply=True, is_active=True).filter(
        Q(starts_at__isnull=True) | Q(starts_at__lte=now),
        Q(ends_at__isnull=True) | Q(ends_at__gt=now),
    )
    # Personal automatic offers (referral rewards) are only looked at for their own customer.
    mine = Q(customer_ids__len=0)
    if customer is not None:
        mine |= Q(customer_ids__contains=[customer.pk])
    for c in autos.filter(mine):
        offer = price_offer(c, items, subtotal, shipping, customer, now=now)
        if not offer.problem and offer.benefit > best.benefit:
            best = offer
    return best


@transaction.atomic
def redeem(order: Any, offer: Offer, customer: User | None) -> None:
    """Inside checkout: lock the coupon, re-check limits, record the use. Raises if it is gone."""
    c = Coupon.objects.select_for_update().get(pk=offer.coupon.pk)  # type: ignore[union-attr]
    if not _live(c, timezone.now()):
        raise PromotionError("coupon_unavailable", "This offer has just ended or run out.", 409)
    problem = _customer_problem(c, customer, placing=order)
    if problem:
        raise PromotionError("coupon_unavailable", problem, 409)
    c.times_used += 1
    c.save(update_fields=["times_used", "updated_at"])
    CouponRedemption.objects.create(
        coupon=c,
        order=order,
        customer=customer,
        discount=offer.discount,
        shipping_discount=offer.shipping_discount,
    )


def release(order: Any) -> None:
    """On cancellation: give the use back so the customer can use the code again."""
    r = CouponRedemption.objects.filter(order=order).select_related("coupon").first()
    if r is None:
        return
    c = Coupon.objects.select_for_update().get(pk=r.coupon_id)
    c.times_used = max(0, c.times_used - 1)
    c.save(update_fields=["times_used", "updated_at"])
    r.delete()


# ---------------------------------------------------------------------------
# Storefront badges (flash sales)
# ---------------------------------------------------------------------------
def badges_for(products: list[Any]) -> dict[Any, dict[str, Any]]:
    """{product id: {label, ends_at}} for live automatic promotions marked ``show_badge``."""
    now = timezone.now()
    promos = [
        c
        for c in Coupon.objects.filter(auto_apply=True, show_badge=True, is_active=True).filter(
            Q(starts_at__isnull=True) | Q(starts_at__lte=now),
            Q(ends_at__isnull=True) | Q(ends_at__gt=now),
        )
        if _live(c, now) and not (c.customer_ids or c.first_order_only)
    ]
    if not promos or not products:
        return {}
    keys = category_keys(products)
    out: dict[Any, dict[str, Any]] = {}
    for p in products:
        item = CartItem(p.pk, p.pk, keys.get(p.pk, set()), p.seller_id, Decimal("0"), 1)
        for c in promos:
            if _matches(c, item):
                out[p.pk] = {"label": _badge(c), "ends_at": c.ends_at}
                break
    return out


def _badge(c: Coupon) -> str:
    if c.kind == Coupon.Kind.PERCENTAGE:
        return f"{c.value.normalize():f}% off"
    if c.kind == Coupon.Kind.FIXED:
        return f"₹{c.value.normalize():f} off"
    if c.kind == Coupon.Kind.FREE_SHIPPING:
        return "Free shipping"
    return f"Buy {c.buy_quantity} get {c.get_quantity}" + (
        "" if c.value == 100 else " at a discount"
    )


# ---------------------------------------------------------------------------
# Admin: create / update coupons
# ---------------------------------------------------------------------------
def _money(value: Any, field_name: str, errors: dict[str, str], *, nullable: bool = True) -> Any:
    if value in (None, ""):
        if not nullable:
            errors[field_name] = "Required."
        return None
    try:
        d = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        errors[field_name] = "Enter an amount."
        return None
    if not d.is_finite() or d < 0 or d > Decimal("99999999"):
        errors[field_name] = "Enter an amount between 0 and 99999999."
        return None
    return d


def _ids(
    raw: Any, field_name: str, model: Any, errors: dict[str, str], **filters: Any
) -> list[Any]:
    if not raw:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_TARGETS:
        errors[field_name] = f"Choose up to {MAX_TARGETS}."
        return []
    try:
        wanted = {str(x) for x in raw}
        found = list(
            model.objects.filter(pk__in=list(wanted), **filters).values_list("pk", flat=True)
        )
    except (ValueError, TypeError, DjangoValidationError):  # malformed ids
        errors[field_name] = "Unknown selection."
        return []
    if len(found) != len(wanted):
        errors[field_name] = "Some selected items do not exist in this store."
    return found


def _when(raw: Any, field_name: str, errors: dict[str, str]) -> Any:
    if raw in (None, ""):
        return None
    dt = parse_datetime(str(raw))
    if dt is None or timezone.is_naive(dt):
        errors[field_name] = "Use a date and time with a timezone."
        return None
    return dt


def _count(raw: Any, field_name: str, errors: dict[str, str]) -> int | None:
    if raw in (None, ""):
        return None
    try:
        n = int(raw)
    except (TypeError, ValueError):
        errors[field_name] = "Enter a whole number."
        return None
    if not 1 <= n <= 10_000_000:
        errors[field_name] = "Enter a number from 1."
        return None
    return n


@transaction.atomic
def save_coupon(actor: User, coupon: Coupon | None, data: dict[str, Any]) -> Coupon:
    from apps.catalog.models import Category, Product
    from apps.marketplace.models import Seller

    errors: dict[str, str] = {}
    c = coupon or Coupon(created_by_id=actor.pk)
    get = lambda k, d=None: data.get(k, getattr(c, k, d) if coupon else d)  # noqa: E731
    c.name = str(get("name") or "").strip()[:120]
    if not c.name:
        errors["name"] = "Required."
    c.description = str(get("description") or "").strip()[:300]
    c.auto_apply = bool(get("auto_apply", False))
    c.code = normalise_code(get("code", ""))
    if c.code and not CODE.match(c.code):
        errors["code"] = "3-40 letters, digits, - or _."
    if not c.code and not c.auto_apply:
        errors["code"] = "Enter a code, or make it an automatic promotion."
    c.kind = str(get("kind") or "")
    if c.kind not in Coupon.Kind.values:
        errors["kind"] = "Choose a coupon type."
    c.value = _money(get("value", 0) or 0, "value", errors, nullable=False) or Decimal("0")
    if c.kind in (Coupon.Kind.PERCENTAGE, Coupon.Kind.BUY_X_GET_Y) and c.value > 100:
        errors["value"] = "At most 100%."
    if c.kind in (Coupon.Kind.PERCENTAGE, Coupon.Kind.FIXED) and c.value <= 0:
        errors["value"] = "Enter the discount."
    if c.kind == Coupon.Kind.BUY_X_GET_Y:
        c.buy_quantity = _count(get("buy_quantity"), "buy_quantity", errors)
        c.get_quantity = _count(get("get_quantity"), "get_quantity", errors)
        if not c.buy_quantity:
            errors.setdefault("buy_quantity", "Required.")
        if not c.get_quantity:
            errors.setdefault("get_quantity", "Required.")
        if c.value <= 0:
            c.value = Decimal("100")
    else:
        c.buy_quantity = c.get_quantity = None
    c.applies_to = str(get("applies_to") or "all")
    if c.applies_to not in Coupon.AppliesTo.values:
        errors["applies_to"] = "Choose what it applies to."
    c.category_ids = _ids(get("category_ids", []), "category_ids", Category, errors)
    c.product_ids = _ids(get("product_ids", []), "product_ids", Product, errors)
    c.seller_ids = _ids(get("seller_ids", []), "seller_ids", Seller, errors)
    if "customer_emails" in data:  # staff type emails; resolved to this store's customers
        raw = data.get("customer_emails") or []
        emails = (
            {str(e).strip().lower() for e in raw if str(e).strip()}
            if isinstance(raw, list)
            else set()
        )
        if len(emails) > MAX_TARGETS:
            errors["customer_emails"] = f"Up to {MAX_TARGETS} customers."
        found = dict(
            User.objects.filter(
                principal_type=PrincipalType.CUSTOMER, email__in=list(emails)
            ).values_list("email", "pk")
        )
        missing = sorted(emails - set(found))
        if missing:
            errors["customer_emails"] = "No customer account: " + ", ".join(missing[:5])
        c.customer_ids = list(found.values())
    else:
        c.customer_ids = _ids(
            get("customer_ids", []),
            "customer_ids",
            User,
            errors,
            principal_type=PrincipalType.CUSTOMER,
        )
    targets = {
        "categories": ("category_ids", c.category_ids),
        "products": ("product_ids", c.product_ids),
        "sellers": ("seller_ids", c.seller_ids),
    }
    if c.applies_to in targets:
        key, chosen = targets[c.applies_to]
        if not chosen:
            errors.setdefault(key, "Choose at least one.")
    c.first_order_only = bool(get("first_order_only", False))
    c.min_subtotal = _money(get("min_subtotal"), "min_subtotal", errors)
    c.max_discount = _money(get("max_discount"), "max_discount", errors)
    c.usage_limit = _count(get("usage_limit"), "usage_limit", errors)
    if c.usage_limit is not None and c.usage_limit < c.times_used:
        errors["usage_limit"] = f"Already used {c.times_used} times."
    c.per_customer_limit = _count(get("per_customer_limit"), "per_customer_limit", errors)
    c.starts_at = _when(get("starts_at"), "starts_at", errors)
    c.ends_at = _when(get("ends_at"), "ends_at", errors)
    if c.starts_at and c.ends_at and c.ends_at <= c.starts_at:
        errors["ends_at"] = "Must be after the start."
    c.show_badge = bool(get("show_badge", False)) and c.auto_apply
    c.is_active = bool(get("is_active", True))
    if errors:
        raise PromotionError("invalid", "Please fix the highlighted fields.", 400, errors)
    try:
        with transaction.atomic():
            c.save()
    except IntegrityError as exc:
        raise PromotionError(
            "duplicate", "That code is already in use.", 409, {"code": "Already in use."}
        ) from exc
    audit.record(
        "marketing.coupon_" + ("updated" if coupon else "created"),
        actor=actor,
        target=c,
        changes={"code": c.code, "kind": c.kind, "value": str(c.value), "active": c.is_active},
    )
    return c


def delete_coupon(actor: User, coupon: Coupon) -> None:
    if coupon.redemptions.exists():
        raise PromotionError(
            "in_use", "This coupon has been used. Pause it instead of deleting it.", 409
        )
    audit.record(
        "marketing.coupon_deleted", actor=actor, target=coupon, changes={"code": coupon.code}
    )
    coupon.delete()


def settings_for_tenant() -> MarketingSettings:
    obj = MarketingSettings.objects.first()
    if obj is None:
        MarketingSettings.objects.bulk_create(
            [MarketingSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = MarketingSettings.objects.get()
    return obj


# ---------------------------------------------------------------------------
# Abandoned cart reminders (store setting, off by default)
# ---------------------------------------------------------------------------
UNSUBSCRIBE_SALT = "promotions.unsubscribe"


def unsubscribe_token(customer: User) -> str:
    from django.core import signing

    return signing.dumps(
        {"u": str(customer.pk), "t": str(customer.tenant_id)}, salt=UNSUBSCRIBE_SALT
    )


def unsubscribe(token: str, request: Any = None) -> bool:
    """One-click opt-out from marketing email (signed link, no sign-in needed). Recorded in the
    consent ledger (Phase 14) as an email opt-out."""
    from django.core import signing

    from apps.campaigns.services import on_unsubscribe

    try:
        data = signing.loads(token, salt=UNSUBSCRIBE_SALT, max_age=60 * 60 * 24 * 365)
    except signing.BadSignature:
        return False
    if not isinstance(data, dict) or str(data.get("t")) != str(require_tenant_id()):
        return False  # a link from another store
    from apps.campaigns.models import CampaignRecipient
    from apps.campaigns.sending import mark_unsubscribed
    from apps.campaigns.services import S, record

    recipient = None
    if data.get("c"):  # a campaign email (Phase 14): also counted in its report
        try:
            recipient = CampaignRecipient.objects.filter(pk=data["c"]).first()
        except (ValueError, TypeError):
            recipient = None
        if recipient is None:
            return False
    customer = None
    if data.get("u"):
        try:
            customer = User.objects.filter(
                pk=data["u"], principal_type=PrincipalType.CUSTOMER
            ).first()
        except (ValueError, TypeError):
            customer = None
    if customer is not None:
        on_unsubscribe(customer, request)
    elif recipient is not None:
        record("email", recipient.email, False, S.UNSUBSCRIBE, request=request)
    else:
        return False
    if recipient is not None:
        mark_unsubscribed(recipient.pk)
    return True


def send_cart_reminders(now: Any = None) -> int:
    """Celery beat: one reminder per idle cart for stores that switched reminders on."""
    from datetime import timedelta

    from django.conf import settings
    from django.db.models import Max
    from django.template.loader import render_to_string

    from apps.campaigns.services import email_opted_out_customers
    from apps.notifications.mail import send_store_mail
    from apps.orders.models import Cart
    from apps.promotions.models import CartReminder
    from apps.tenancy.models import Tenant, TenantDomain
    from core.tenant_context import rls_bypass, tenant_context

    now = now or timezone.now()
    with rls_bypass():
        enabled = list(
            MarketingSettings.objects.filter(abandoned_cart_enabled=True).values_list(
                "tenant_id", "abandoned_cart_hours"
            )
        )
        tenants = {t.pk: t for t in Tenant.objects.filter(pk__in=[t for t, _ in enabled])}
    sent = 0
    for tenant_id, hours in enabled:
        tenant = tenants.get(tenant_id)
        if tenant is None or not tenant.is_active:
            continue
        with tenant_context(tenant):
            domain = (
                TenantDomain.objects.filter(
                    tenant_id=tenant.pk,
                    is_primary=True,
                    verification_status=TenantDomain.Verification.VERIFIED,
                )
                .values_list("domain", flat=True)
                .first()
            )
            if domain is None:
                continue
            idle_before = now - timedelta(hours=hours)
            carts = (
                Cart.objects.filter(
                    customer__isnull=False,
                    customer__status=User.Status.ACTIVE,
                    customer__email_verified_at__isnull=False,
                )
                .exclude(customer__in=email_opted_out_customers())
                .annotate(last=Max("lines__updated_at"))
                .filter(last__lte=idle_before, last__gte=now - timedelta(days=7))
                .select_related("customer")
            )
            for cart in carts[:500]:
                reminder = CartReminder.objects.filter(cart=cart).first()
                if reminder and reminder.cart_updated_at >= cart.last:
                    continue  # already reminded about this cart state
                names = [
                    ln.variant.product.name
                    for ln in cart.lines.select_related("variant__product")[:5]
                ]
                base = f"{settings.PUBLIC_URL_SCHEME}://{domain}"
                context = {
                    "customer": cart.customer,
                    "store": tenant.name,
                    "count": cart.lines.count(),
                    "names": names,
                    "cart_link": f"{base}/cart",
                    "unsubscribe_link": f"{base}/unsubscribe?token="
                    + unsubscribe_token(cart.customer),
                }
                send_store_mail(
                    f"You left something in your cart at {tenant.name}",
                    render_to_string("promotions/cart_reminder.txt", context),
                    [cart.customer.email],
                )
                CartReminder.objects.update_or_create(
                    cart=cart, defaults={"cart_updated_at": cart.last, "sent_at": now}
                )
                sent += 1
    return sent

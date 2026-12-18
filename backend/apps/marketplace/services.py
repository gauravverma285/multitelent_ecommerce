"""Marketplace business rules (gated: nothing here runs unless the store turned it on)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.text import slugify

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.catalog.attributes import AttributeValueError, clean_text
from apps.catalog.models import Category, Product
from apps.customers.services import CustomerDataError, clean_address, normalise_phone
from apps.inventory import services as inventory
from apps.inventory.models import Location
from apps.marketplace.models import (
    CommissionRule,
    LedgerEntry,
    MarketplaceSettings,
    Payout,
    Seller,
    SellerOrder,
    SellerReview,
    ShippingZone,
)
from apps.notifications import sellers as seller_notify
from core.tenant_context import require_tenant_id

GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCOUNT = re.compile(r"^\d{9,18}$")
CENT = Decimal("0.01")

#: Courier tracking pages (logistics: manual courier with known tracking links).
CARRIERS = {
    "Delhivery": "https://www.delhivery.com/track/package/{n}",
    "Blue Dart": "https://www.bluedart.com/web/guest/trackdartresult?trackFor=0&trackNo={n}",
    "DTDC": "https://www.dtdc.in/tracking.asp?strCnno={n}",
    "India Post": "https://www.indiapost.gov.in/_layouts/15/dop.portal.tracking/trackconsignment.aspx?consignment={n}",
    "Ekart": "https://ekartlogistics.com/shipmenttrack/{n}",
    "Xpressbees": "https://www.xpressbees.com/shipment/tracking?awbNo={n}",
}


class MarketplaceError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def _text(
    data: dict[str, Any],
    key: str,
    errors: dict[str, str],
    *,
    max_length: int,
    required: bool = True,
    multiline: bool = False,
) -> str:
    try:
        out = clean_text(data.get(key) or "", max_length=max_length, multiline=multiline)
    except AttributeValueError as exc:
        errors[key] = exc.message
        return ""
    if required and not out:
        errors[key] = "Required."
    return out


def _money(value: Any, field: str, errors: dict[str, str], *, allow_zero: bool = True) -> Decimal:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, TypeError):
        errors[field] = "Use an amount."
        return Decimal("0")
    if not d.is_finite() or d < 0 or (d == 0 and not allow_zero) or d > Decimal("9999999.99"):
        errors[field] = "Out of range."
        return Decimal("0")
    return d.quantize(CENT)


# ---------------------------------------------------------------------------
# Gating and settings
# ---------------------------------------------------------------------------
def settings_for_tenant() -> MarketplaceSettings:
    obj = MarketplaceSettings.objects.first()
    if obj is None:
        MarketplaceSettings.objects.bulk_create(
            [MarketplaceSettings(tenant_id=require_tenant_id())], ignore_conflicts=True
        )
        obj = MarketplaceSettings.objects.get()
    return obj


def module_enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("multivendor")


def marketplace_active() -> bool:
    """On only when the module is enabled (and in the plan) AND marketplace mode is switched on."""
    return module_enabled() and settings_for_tenant().enabled


def require_active() -> None:
    if not marketplace_active():
        raise MarketplaceError("not_found", "Not found.", 404)


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> MarketplaceSettings:
    s = settings_for_tenant()
    errors: dict[str, str] = {}
    if "enabled" in data:
        if data["enabled"] and not module_enabled():
            raise MarketplaceError(
                "module_disabled",
                "Enable the multi-vendor module (Modules) before turning the marketplace on.",
                409,
            )
        s.enabled = bool(data["enabled"])
    if "require_product_approval" in data:
        s.require_product_approval = bool(data["require_product_approval"])
    if "default_commission_type" in data:
        if data["default_commission_type"] not in MarketplaceSettings.CommissionType.values:
            errors["default_commission_type"] = "Choose percentage or fixed."
        else:
            s.default_commission_type = data["default_commission_type"]
    if "default_commission_value" in data:
        s.default_commission_value = _money(
            data["default_commission_value"], "default_commission_value", errors
        )
        if s.default_commission_type == "percentage" and s.default_commission_value > 100:
            errors["default_commission_value"] = "At most 100%."
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "marketplace.settings_updated", actor=actor, target=s, changes={"enabled": s.enabled}
    )
    return s


# ---------------------------------------------------------------------------
# Applications and seller lifecycle
# ---------------------------------------------------------------------------
@transaction.atomic
def apply(data: dict[str, Any]) -> Seller:
    """Public seller application (marketplace must be on)."""
    require_active()
    from apps.payments.services import encrypt

    errors: dict[str, str] = {}
    fields = {
        "business_name": _text(data, "business_name", errors, max_length=150),
        "display_name": _text(data, "display_name", errors, max_length=80),
        "contact_name": _text(data, "contact_name", errors, max_length=120),
        "description": _text(
            data, "description", errors, max_length=2000, required=False, multiline=True
        ),
        "bank_account_name": _text(data, "bank_account_name", errors, max_length=120),
    }
    email = str(data.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,189}\.[a-z]{2,}", email):
        errors["email"] = "Enter a valid email address."
    phone = normalise_phone(str(data.get("phone") or ""), "IN")
    if phone is None:
        errors["phone"] = "Enter a 10-digit mobile number."
    gstin = str(data.get("gstin") or "").strip().upper()
    if gstin and not GSTIN.match(gstin):
        errors["gstin"] = "Enter a valid 15-character GSTIN."
    pan = str(data.get("pan") or "").strip().upper()
    if not PAN.match(pan):
        errors["pan"] = "Enter a valid PAN (e.g. ABCDE1234F)."
    if gstin and pan and gstin[2:12] != pan:
        errors["gstin"] = "The GSTIN must contain your PAN."
    ifsc = str(data.get("bank_ifsc") or "").strip().upper()
    if not IFSC.match(ifsc):
        errors["bank_ifsc"] = "Enter a valid IFSC (e.g. HDFC0001234)."
    account = re.sub(r"\s", "", str(data.get("bank_account_number") or ""))
    if not ACCOUNT.match(account):
        errors["bank_account_number"] = "Enter the account number (9 to 18 digits)."
    try:
        address = clean_address(
            data.get("pickup_address") if isinstance(data.get("pickup_address"), dict) else {}
        )
        address.pop("label", None)
    except CustomerDataError as exc:
        errors.update({f"pickup_address.{k}": v for k, v in exc.fields.items()})
        address = {}
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    if Seller.objects.filter(email=email).exists():
        raise MarketplaceError(
            "already_applied",
            "An application with this email already exists.",
            409,
            {"email": "Already applied."},
        )
    base = slugify(fields["display_name"])[:70] or "seller"
    slug, n = base, 2
    while Seller.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    seller = Seller.objects.create(
        **fields,
        slug=slug,
        email=email,
        phone=phone or "",
        gstin=gstin,
        pan=pan,
        pickup_address=address,
        bank_ifsc=ifsc,
        bank_account_number_enc=encrypt(account),
        bank_account_last4=account[-4:],
    )
    audit.record("marketplace.seller_applied", target=seller, changes={"slug": slug})
    return seller


@transaction.atomic
def approve_seller(actor: User, seller: Seller) -> Seller:
    seller = Seller.objects.select_for_update().get(pk=seller.pk)
    if seller.status != Seller.Status.PENDING:
        raise MarketplaceError("bad_status", "Only pending applications can be approved.", 409)
    if User.objects.filter(principal_type=PrincipalType.SELLER, email=seller.email).exists():
        raise MarketplaceError("exists", "A seller account with this email already exists.", 409)
    user = User(
        principal_type=PrincipalType.SELLER,
        email=seller.email,
        first_name=seller.contact_name[:100],
        phone=seller.phone,
    )
    user.set_unusable_password()
    user.save()
    a = seller.pickup_address
    loc = Location.objects.create(
        code=f"seller-{seller.slug}"[:40],
        name=f"{seller.display_name} (seller)"[:120],
        type=Location.Type.SELLER,
        address_line1=a.get("line1", "")[:200],
        city=a.get("city", "")[:100],
        state=a.get("state", "")[:100],
        postal_code=a.get("postal_code", "")[:20],
        country="IN",
        phone=seller.phone,
        fulfils_online=True,
        seller_id=seller.pk,
    )
    seller.user, seller.location, seller.status, seller.approved_at = (
        user,
        loc,
        Seller.Status.APPROVED,
        timezone.now(),
    )
    seller.save()
    from apps.rbac.governance import send_invitation

    send_invitation(user)
    audit.record(
        "marketplace.seller_approved", actor=actor, target=seller, changes={"slug": seller.slug}
    )
    return seller


@transaction.atomic
def set_seller_status(actor: User, seller: Seller, status: str, reason: str = "") -> Seller:
    seller = Seller.objects.select_for_update().get(pk=seller.pk)
    allowed = {
        Seller.Status.PENDING: {Seller.Status.REJECTED},
        Seller.Status.APPROVED: {Seller.Status.SUSPENDED},
        Seller.Status.SUSPENDED: {Seller.Status.APPROVED},
    }
    if status not in allowed.get(seller.status, set()):
        raise MarketplaceError(
            "bad_status", f"A {seller.status} seller cannot become {status}.", 409
        )
    seller.status = status
    seller.rejection_reason = reason[:300]
    seller.save(update_fields=["status", "rejection_reason", "updated_at"])
    if status == Seller.Status.SUSPENDED and seller.user_id:
        from apps.accounts.sessions import revoke_all_for_user

        revoke_all_for_user(seller.user, "seller_suspended")
    seller_notify.account_status(seller, status, reason[:300])
    audit.record(
        f"marketplace.seller_{status}", actor=actor, target=seller, changes={"reason": reason[:100]}
    )
    return seller


def seller_for_user(user: User) -> Seller:
    """The signed-in seller's own profile. Suspended / unknown sellers cannot act."""
    require_active()
    seller = Seller.objects.filter(user=user).first()
    if seller is None or seller.status != Seller.Status.APPROVED:
        raise MarketplaceError("seller_inactive", "Your seller account is not active.", 403)
    return seller


# ---------------------------------------------------------------------------
# Seller products and stock
# ---------------------------------------------------------------------------
def _own_assets(seller: Seller, data: dict[str, Any]) -> None:
    from apps.builder.models import MediaAsset

    ids = {str((m or {}).get("asset")) for m in data.get("media") or [] if isinstance(m, dict)}
    for v in data.get("variants") or []:
        if isinstance(v, dict):
            ids.update(str(a) for a in v.get("media") or [])
    if (
        ids
        and MediaAsset.objects.filter(pk__in=list(ids))
        .exclude(created_by_id=seller.user_id)
        .exists()
    ):
        raise MarketplaceError(
            "invalid", "Use images you uploaded.", 400, {"media": "Not your image."}
        )


@transaction.atomic
def save_seller_product(seller: Seller, product: Product | None, data: dict[str, Any]) -> Product:
    from apps.catalog import services as catalog

    if product is not None and product.seller_id != seller.pk:
        raise MarketplaceError("not_found", "Not found.", 404)
    if data.get("type") == Product.Type.BUNDLE:
        raise MarketplaceError(
            "invalid", "Sellers cannot create bundles.", 400, {"type": "Not allowed."}
        )
    if data.get("is_downloadable"):
        raise MarketplaceError(
            "invalid",
            "Downloadable products are sold by the store only.",
            400,
            {"is_downloadable": "Not allowed."},
        )
    _own_assets(seller, data)
    wants_live = data.get("status") == Product.Status.ACTIVE
    try:
        saved = catalog.save_product(seller.user, product, data, publish_allowed=True)
    except catalog.CatalogError as exc:
        raise MarketplaceError(exc.code, exc.detail, exc.status, exc.fields) from exc
    needs_review = settings_for_tenant().require_product_approval
    saved.seller = seller
    saved.approval_status = "pending" if needs_review else "approved"
    if not wants_live:
        saved.approval_status = "approved" if not needs_review else saved.approval_status
    saved.rejection_reason = ""
    saved.save(update_fields=["seller", "approval_status", "rejection_reason", "updated_at"])
    return saved


@transaction.atomic
def review_product(actor: User, product: Product, approve: bool, reason: str = "") -> Product:
    if product.seller_id is None:
        raise MarketplaceError("invalid", "Only seller products need approval.", 400)
    product.approval_status = "approved" if approve else "rejected"
    product.rejection_reason = "" if approve else reason[:300]
    product.save(update_fields=["approval_status", "rejection_reason", "updated_at"])
    seller_notify.product_reviewed(product)
    audit.record(
        "marketplace.product_" + ("approved" if approve else "rejected"),
        actor=actor,
        target=product,
        changes={"reason": reason[:100]},
    )
    return product


def seller_adjust_stock(seller: Seller, data: dict[str, Any]) -> Any:
    from apps.catalog.models import ProductVariant

    variant = (
        ProductVariant.objects.filter(pk=data.get("variant"), product__seller=seller).first()
        if data.get("variant")
        else None
    )
    if variant is None:
        raise MarketplaceError("not_found", "Product not found.", 404)
    try:
        return inventory.adjust(seller.user, {**data, "location": str(seller.location_id)})
    except inventory.InventoryError as exc:
        raise MarketplaceError(exc.code, exc.detail, exc.status, exc.fields) from exc


# ---------------------------------------------------------------------------
# Commission and order split
# ---------------------------------------------------------------------------
def commission_for(product: Product, line_total: Decimal, quantity: int) -> tuple[Decimal, str]:
    """Most specific rule wins: product -> seller -> category (deepest first) -> store default."""
    rule = CommissionRule.objects.filter(scope="product", product=product).first()
    label = "product"
    if rule is None and product.seller_id:
        rule, label = (
            CommissionRule.objects.filter(scope="seller", seller_id=product.seller_id).first(),
            "seller",
        )
    if rule is None and product.primary_category_id:
        cat = Category.objects.filter(pk=product.primary_category_id).first()
        if cat:
            rules = {
                r.category.id.hex: r
                for r in CommissionRule.objects.filter(scope="category").select_related("category")
            }
            for h in [h for h in cat.path.split("/") if h][::-1]:  # deepest category first
                if h in rules:
                    rule, label = rules[h], f"category:{rules[h].category.slug}"
                    break
    if rule is None:
        s = settings_for_tenant()
        kind, value, label = s.default_commission_type, s.default_commission_value, "default"
    else:
        kind, value = rule.commission_type, rule.value
    amount = (line_total * value / 100) if kind == "percentage" else value * quantity
    amount = min(line_total, max(Decimal("0"), amount)).quantize(CENT, rounding=ROUND_HALF_UP)
    return amount, f"{label} ({value}{'%' if kind == 'percentage' else ' per unit'})"[:60]


def split_order(order: Any) -> list[SellerOrder]:
    """Inside checkout: assign seller lines, take commission, open one sub-order per seller."""
    if not marketplace_active():
        return []
    groups: dict[Any, list[Any]] = defaultdict(list)
    for ln in order.lines.select_related("product"):
        if ln.product is not None and ln.product.seller_id:
            # Commission on what the customer paid (coupon discounts are shared with the
            # seller; loyalty points are the store's cost, Phase 14).
            amount, label = commission_for(ln.product, ln.seller_total, ln.quantity)
            ln.seller_id, ln.commission_amount, ln.commission_rule = (
                ln.product.seller_id,
                amount,
                label,
            )
            ln.save(update_fields=["seller", "commission_amount", "commission_rule", "updated_at"])
            groups[ln.product.seller_id].append(ln)
    out = []
    for i, (seller_id, lines) in enumerate(groups.items(), start=1):
        subtotal = sum((ln.seller_total for ln in lines), Decimal("0"))
        commission = sum((ln.commission_amount for ln in lines), Decimal("0"))
        out.append(
            SellerOrder.objects.create(
                order=order,
                seller_id=seller_id,
                number=f"{order.number}-V{i}",
                status=SellerOrder.Status.AWAITING_PAYMENT
                if order.status == "pending_payment"
                else SellerOrder.Status.PENDING,
                subtotal=subtotal,
                commission_total=commission,
                earning_total=subtotal - commission,
            )
        )
    for so in out:
        if so.status == SellerOrder.Status.PENDING:
            seller_notify.new_order(so)
    return out


def on_order_confirmed(order: Any) -> None:
    waiting = list(
        SellerOrder.objects.filter(
            order=order, status=SellerOrder.Status.AWAITING_PAYMENT
        ).select_related("seller")
    )
    SellerOrder.objects.filter(pk__in=[so.pk for so in waiting]).update(
        status=SellerOrder.Status.PENDING
    )
    for so in waiting:
        seller_notify.new_order(so)


def on_order_cancelled(order: Any) -> None:
    open_orders = SellerOrder.objects.filter(order=order).exclude(
        status__in=[
            SellerOrder.Status.DELIVERED,
            SellerOrder.Status.REJECTED,
            SellerOrder.Status.CANCELLED,
        ]
    )
    # Tell the sellers who were asked to act (not those still waiting for payment).
    for so in open_orders.exclude(status=SellerOrder.Status.AWAITING_PAYMENT).select_related(
        "seller"
    ):
        seller_notify.order_cancelled(so)
    open_orders.update(status=SellerOrder.Status.CANCELLED)


def on_shipment_delivered(shipment: Any) -> None:
    so = SellerOrder.objects.select_for_update().filter(shipment=shipment).first()
    if so is None or so.status == SellerOrder.Status.DELIVERED:
        return
    from apps.orders.services import checkout_settings

    now = timezone.now()
    so.status, so.delivered_at = SellerOrder.Status.DELIVERED, now
    so.save(update_fields=["status", "delivered_at", "updated_at"])
    LedgerEntry.objects.create(
        seller_id=so.seller_id,
        kind=LedgerEntry.Kind.EARNING,
        amount=so.earning_total,
        seller_order=so,
        available_at=now + timedelta(days=checkout_settings().return_window_days),
        reference=so.number,
        note=f"Delivered order {so.order.number}",
    )


def on_return_received(rr: Any) -> None:
    """Returned seller items: take back the seller's earning for those units (immediately)."""
    by_seller: dict[Any, Decimal] = defaultdict(Decimal)
    for rl in rr.lines.select_related("order_line"):
        ln = rl.order_line
        if ln.seller_id and ln.quantity:
            per_unit = (ln.seller_total - ln.commission_amount) / ln.quantity
            by_seller[ln.seller_id] += (per_unit * rl.quantity).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
    for seller_id, amount in by_seller.items():
        so = SellerOrder.objects.filter(order_id=rr.order_id, seller_id=seller_id).first()
        LedgerEntry.objects.create(
            seller_id=seller_id,
            kind=LedgerEntry.Kind.REVERSAL,
            amount=-amount,
            seller_order=so,
            available_at=timezone.now(),
            reference=rr.number,
            note="Customer return",
        )


# ---------------------------------------------------------------------------
# Seller fulfilment
# ---------------------------------------------------------------------------
def _own_order(seller: Seller, so: SellerOrder) -> SellerOrder:
    so = SellerOrder.objects.select_for_update().filter(pk=so.pk, seller=seller).first()
    if so is None:
        raise MarketplaceError("not_found", "Not found.", 404)
    return so


@transaction.atomic
def accept(seller: Seller, so: SellerOrder) -> SellerOrder:
    so = _own_order(seller, so)
    if so.status != SellerOrder.Status.PENDING:
        raise MarketplaceError("bad_status", "Only new orders can be accepted.", 409)
    so.status, so.accepted_at = SellerOrder.Status.ACCEPTED, timezone.now()
    so.save(update_fields=["status", "accepted_at", "updated_at"])
    from apps.orders.services import _event

    _event(so.order, "status", f"{seller.display_name} accepted their items.")
    return so


@transaction.atomic
def reject(seller: Seller, so: SellerOrder, reason: str) -> SellerOrder:
    so = _own_order(seller, so)
    if so.status not in (SellerOrder.Status.PENDING, SellerOrder.Status.ACCEPTED):
        raise MarketplaceError("bad_status", "This order can no longer be rejected.", 409)
    order = so.order
    from apps.orders import services as orders

    so.status, so.reject_reason = SellerOrder.Status.REJECTED, reason[:300]
    so.save(update_fields=["status", "reject_reason", "updated_at"])
    others_open = any(
        ln.quantity > ln.cancelled_quantity for ln in order.lines.exclude(seller=seller)
    )
    if not others_open:
        # Nothing else left in the order: cancel it (restock + refund if paid).
        orders.cancel_order(seller.user, order, f"The seller could not fulfil it: {reason}"[:200])
    else:
        # Phase 12: refund this seller's items automatically; the rest of the order goes on.
        orders.cancel_seller_lines(seller.user, order, seller.pk, seller.display_name)
        orders._event(
            order,
            "note",
            f"Seller {seller.display_name} rejected {so.number}: {reason}",
            internal=True,
        )
    return so


@transaction.atomic
def pack(seller: Seller, so: SellerOrder) -> SellerOrder:
    so = _own_order(seller, so)
    if so.status != SellerOrder.Status.ACCEPTED:
        raise MarketplaceError("bad_status", "Accept the order before packing it.", 409)
    so.status = SellerOrder.Status.PACKED
    so.save(update_fields=["status", "updated_at"])
    return so


def tracking_url(carrier: str, number: str) -> str:
    template = CARRIERS.get(carrier)
    return template.format(n=re.sub(r"[^A-Za-z0-9-]", "", number)) if template and number else ""


@transaction.atomic
def dispatch(seller: Seller, so: SellerOrder, data: dict[str, Any]) -> SellerOrder:
    so = _own_order(seller, so)
    if so.status not in (SellerOrder.Status.ACCEPTED, SellerOrder.Status.PACKED):
        raise MarketplaceError("bad_status", "Accept the order before dispatching it.", 409)
    from apps.orders import services as orders

    lines = {
        str(ln.pk): ln.quantity - ln.shipped_quantity
        for ln in so.order.lines.filter(seller=seller, requires_shipping=True)
        if ln.quantity > ln.shipped_quantity
    }
    carrier = str(data.get("carrier") or "")[:80]
    number = str(data.get("tracking_number") or "")[:80]
    try:
        shipment = orders.create_shipment(
            seller.user,
            so.order,
            {
                "lines": lines,
                "carrier": carrier,
                "tracking_number": number,
                "tracking_url": data.get("tracking_url") or tracking_url(carrier, number),
            },
        )
    except orders.OrderError as exc:
        raise MarketplaceError(exc.code, exc.detail, exc.status, exc.fields) from exc
    so.status, so.shipment, so.dispatched_at = (
        SellerOrder.Status.DISPATCHED,
        shipment,
        timezone.now(),
    )
    so.save(update_fields=["status", "shipment", "dispatched_at", "updated_at"])
    return so


# ---------------------------------------------------------------------------
# Couriers (Phase 13): sellers book through their own courier account, or the store's
# ---------------------------------------------------------------------------
@transaction.atomic
def set_courier_pickup(actor: User, seller: Seller, data: dict[str, Any]) -> Seller:
    """The store names this seller's pickup location in the store's courier account."""
    errors: dict[str, str] = {}
    name = _text(data, "courier_pickup_location", errors, max_length=100, required=False)
    pin = _text(data, "courier_pickup_postcode", errors, max_length=6, required=False)
    if pin and not re.fullmatch(r"[1-9][0-9]{5}", pin):
        errors["courier_pickup_postcode"] = "Enter a 6-digit PIN code."
    if name and not pin:
        errors["courier_pickup_postcode"] = "Enter the PIN code of that pickup location."
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    seller.courier_pickup_location, seller.courier_pickup_postcode = name, pin
    seller.save(update_fields=["courier_pickup_location", "courier_pickup_postcode", "updated_at"])
    audit.record(
        "marketplace.seller_courier_pickup", actor=actor, target=seller, changes={"name": name}
    )
    return seller


def courier_options(seller: Seller) -> list[dict[str, Any]]:
    """Courier accounts this seller can book with: their own enabled ones, then the store's
    default account when the store shares it."""
    from apps.integrations import services as integrations
    from apps.orders.courier import courier_settings

    options = [
        {"account": str(a.pk), "label": a.label, "provider": a.provider, "ready": True, "note": ""}
        for a in integrations.usable_accounts("courier", seller=seller)
    ]
    s = courier_settings()
    store = s.default_account
    if (
        s.sellers_may_use_store_courier
        and store is not None
        and store.pk in {a.pk for a in integrations.usable_accounts("courier")}
    ):
        options.append(
            {
                "account": "store",
                "label": f"Store account ({store.label})",
                "provider": store.provider,
                "ready": bool(seller.courier_pickup_location),
                "note": ""
                if seller.courier_pickup_location
                else "The store has not set your pickup location in its courier account yet.",
            }
        )
    return options


def _courier_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    from apps.orders.services import OrderError

    try:
        return fn(*args, **kwargs)
    except OrderError as exc:
        raise MarketplaceError(exc.code, exc.detail, exc.status, exc.fields) from exc


def _dispatchable(seller: Seller, so: SellerOrder) -> SellerOrder:
    so = _own_order(seller, so)
    if so.status not in (SellerOrder.Status.ACCEPTED, SellerOrder.Status.PACKED):
        raise MarketplaceError("bad_status", "Accept the order before dispatching it.", 409)
    return so


def courier_rates(seller: Seller, so: SellerOrder, data: dict[str, Any]) -> dict[str, Any]:
    from apps.orders import courier

    so = _dispatchable(seller, so)
    body = {k: v for k, v in data.items() if k != "lines"}
    return _courier_call(courier.order_rates, so.order, body, seller=seller)


def book_courier(seller: Seller, so: SellerOrder, data: dict[str, Any]) -> SellerOrder:
    from apps.orders import courier

    so = _dispatchable(seller, so)
    body = {k: v for k, v in data.items() if k != "lines"}
    shipment = _courier_call(courier.book, seller.user, so.order, body, seller=seller)
    with transaction.atomic():
        so = SellerOrder.objects.select_for_update().get(pk=so.pk)
        so.status, so.shipment, so.dispatched_at = (
            SellerOrder.Status.DISPATCHED,
            shipment,
            timezone.now(),
        )
        so.save(update_fields=["status", "shipment", "dispatched_at", "updated_at"])
    return so


def cancel_courier(seller: Seller, so: SellerOrder) -> SellerOrder:
    from apps.orders import courier

    so = _own_order(seller, so)
    if so.shipment is None or so.shipment.courier_account_id is None:
        raise MarketplaceError("not_courier", "This order has no courier booking.", 409)
    _courier_call(courier.cancel_booking, seller.user, so.shipment)
    so.refresh_from_db()
    return so


def courier_label(seller: Seller, so: SellerOrder) -> str:
    from apps.orders import courier

    so = _own_order(seller, so)
    if so.shipment is None or so.shipment.courier_account_id is None:
        raise MarketplaceError("not_courier", "This order has no courier booking.", 409)
    return str(_courier_call(courier.label, so.shipment))


# ---------------------------------------------------------------------------
# Money: balances and payouts
# ---------------------------------------------------------------------------
def balance(seller: Seller) -> dict[str, Decimal]:
    """``available`` already excludes payouts in progress (``in_payout``: proposed, approved or
    being paid); ``paid_out`` counts payouts that finished."""
    from apps.marketplace.payouts import in_payout

    now = timezone.now()
    qs = LedgerEntry.objects.filter(seller=seller)
    available = qs.filter(available_at__lte=now).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    held = qs.filter(available_at__gt=now).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    paid = -(
        qs.filter(kind=LedgerEntry.Kind.PAYOUT).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    )
    earned = qs.filter(kind=LedgerEntry.Kind.EARNING).aggregate(s=Sum("amount"))["s"] or Decimal(
        "0"
    )
    pending = in_payout(seller)
    return {
        "available": available,
        "held": held,
        "in_payout": pending,
        "paid_out": paid - pending,
        "lifetime_earnings": earned,
    }


@transaction.atomic
def create_payout(actor: User, seller: Seller, data: dict[str, Any]) -> Payout:
    seller = Seller.objects.select_for_update().get(pk=seller.pk)  # serialise payouts per seller
    errors: dict[str, str] = {}
    amount = _money(data.get("amount"), "amount", errors, allow_zero=False)
    reference = _text(data, "reference", errors, max_length=60)
    note = _text(data, "note", errors, max_length=300, required=False)
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    available = balance(seller)["available"]
    if amount > available:
        raise MarketplaceError(
            "insufficient_balance",
            f"Only {available} is available to pay out.",
            409,
            {"amount": f"At most {available}."},
        )
    payout = Payout.objects.create(
        seller=seller, amount=amount, reference=reference, note=note, created_by_id=actor.pk
    )
    LedgerEntry.objects.create(
        seller=seller,
        kind=LedgerEntry.Kind.PAYOUT,
        amount=-amount,
        available_at=timezone.now(),
        reference=reference,
        note="Payout",
        created_by_id=actor.pk,
        payout=payout,
    )
    audit.record(
        "marketplace.payout_created",
        actor=actor,
        target=seller,
        changes={"amount": str(amount), "reference": reference},
    )
    seller_notify.payout(payout)
    return payout


# ---------------------------------------------------------------------------
# Reviews and analytics
# ---------------------------------------------------------------------------
@transaction.atomic
def review_seller(customer: User, so: SellerOrder, rating: Any, body: str) -> SellerReview:
    if so.order.customer_id != customer.pk:
        raise MarketplaceError("not_found", "Not found.", 404)
    if so.status != SellerOrder.Status.DELIVERED:
        raise MarketplaceError(
            "not_eligible", "You can rate the seller once your items are delivered.", 403
        )
    if not isinstance(rating, int) or not 1 <= rating <= 5:
        raise MarketplaceError("invalid", "Choose 1 to 5 stars.", 400, {"rating": "1 to 5."})
    if SellerReview.objects.filter(seller_order=so).exists():
        raise MarketplaceError(
            "already_reviewed", "You already rated this seller for this order.", 409
        )
    errors: dict[str, str] = {}
    text = _text({"body": body}, "body", errors, max_length=1000, required=False, multiline=True)
    if errors:
        raise MarketplaceError("invalid", "Please fix the review.", 400, errors)
    return SellerReview.objects.create(
        seller_order=so, seller=so.seller, customer=customer, rating=rating, body=text
    )


def seller_rating(seller: Seller) -> dict[str, Any]:
    agg = SellerReview.objects.filter(seller=seller).aggregate(n=Count("id"), total=Sum("rating"))
    return {"count": agg["n"], "average": round(agg["total"] / agg["n"], 1) if agg["n"] else None}


def analytics(seller: Seller, days: int = 30) -> dict[str, Any]:
    since = timezone.now() - timedelta(days=days)
    live = SellerOrder.objects.filter(seller=seller, created_at__gte=since).exclude(
        status__in=[
            SellerOrder.Status.CANCELLED,
            SellerOrder.Status.REJECTED,
            SellerOrder.Status.AWAITING_PAYMENT,
        ]
    )
    daily = (
        live.annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(orders=Count("id"), sales=Sum("subtotal"), earnings=Sum("earning_total"))
        .order_by("day")
    )
    from apps.orders.models import OrderLine

    top = (
        OrderLine.objects.filter(seller=seller, order__seller_orders__in=live)
        .values("product_name")
        .annotate(units=Sum("quantity"), sales=Sum("line_total"))
        .order_by("-units")[:5]
    )
    totals = live.aggregate(
        orders=Count("id"), sales=Sum("subtotal"), earnings=Sum("earning_total")
    )
    return {
        "days": days,
        "orders": totals["orders"] or 0,
        "sales": totals["sales"] or Decimal("0"),
        "earnings": totals["earnings"] or Decimal("0"),
        "pending": SellerOrder.objects.filter(
            seller=seller, status=SellerOrder.Status.PENDING
        ).count(),
        "daily": [
            {"day": d["day"], "orders": d["orders"], "sales": d["sales"], "earnings": d["earnings"]}
            for d in daily
        ],
        "top_products": [
            {"name": t["product_name"], "units": t["units"], "sales": t["sales"]} for t in top
        ],
    }


# ---------------------------------------------------------------------------
# Logistics: shipping zones
# ---------------------------------------------------------------------------
def zone_for(address: dict[str, Any] | None) -> ShippingZone | None:
    if not address:
        return None
    pin = str(address.get("postal_code") or "")
    state = str(address.get("state") or "")
    zones = list(ShippingZone.objects.all())
    best, best_len = None, 0
    for z in zones:
        for prefix in z.pin_prefixes or []:
            if pin.startswith(str(prefix)) and len(str(prefix)) > best_len:
                best, best_len = z, len(str(prefix))
    if best:
        return best
    return next((z for z in zones if state and state in (z.states or [])), None)


@transaction.atomic
def save_zone(actor: User, zone: ShippingZone | None, data: dict[str, Any]) -> ShippingZone:
    from apps.customers.services import INDIAN_STATES

    errors: dict[str, str] = {}
    name = _text(data, "name", errors, max_length=80)
    rate = _money(data.get("rate", 0), "rate", errors)
    free = (
        None
        if data.get("free_above") in (None, "")
        else _money(data["free_above"], "free_above", errors)
    )
    prefixes = data.get("pin_prefixes") or []
    if (
        not isinstance(prefixes, list)
        or len(prefixes) > 200
        or any(not re.fullmatch(r"[1-9]\d{0,5}", str(p)) for p in prefixes)
    ):
        errors["pin_prefixes"] = "Use 1 to 6 leading PIN digits, e.g. 560."
    states = data.get("states") or []
    if not isinstance(states, list) or any(s not in INDIAN_STATES for s in states):
        errors["states"] = "Choose Indian states or union territories."
    if not prefixes and not states:
        errors["pin_prefixes"] = "Add PIN prefixes or states."
    if errors:
        raise MarketplaceError("invalid", "Please fix the highlighted fields.", 400, errors)
    zone = zone or ShippingZone()
    zone.name, zone.rate, zone.free_above = name, rate, free
    zone.pin_prefixes, zone.states = [str(p) for p in prefixes], states
    zone.save()
    audit.record("logistics.zone_saved", actor=actor, target=zone, changes={"name": name})
    return zone

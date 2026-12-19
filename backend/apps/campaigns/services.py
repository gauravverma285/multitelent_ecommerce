"""Marketing consent and segments (Phase 14, module ``campaigns``).

Consent:

* ``record`` appends an opt-in or opt-out for one channel and address. A choice equal to the
  current one is not repeated, so the history shows changes only.
* The current choice is the latest entry for the channel and address ("latest wins").
* Email consent is matched on the customer's email; WhatsApp consent on the number, and on the
  customer when known (a STOP reply carries only the number).

Segments are saved rules over customers, combined with AND (see ``RULES``), worked out each time
they are used.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db.models import (
    Count,
    DecimalField,
    Exists,
    F,
    Max,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounts.models import PrincipalType, User
from apps.audit import services as audit
from apps.campaigns.models import Channel, MarketingConsent, Segment
from core.net import client_ip

log = logging.getLogger(__name__)
S = MarketingConsent.Source
MAX_RULES = 12


class CampaignError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("campaigns")


def whatsapp_offered() -> bool:
    """WhatsApp offers can be asked for only when the store's WhatsApp is set up."""
    from apps.whatsapp.services import offered_at_checkout

    return offered_at_checkout()


# --- consent ---------------------------------------------------------------------------------


def normalize(channel: str, raw: Any) -> str | None:
    if channel == Channel.EMAIL:
        text = str(raw or "").strip().lower()
        return text if "@" in text and len(text) <= 254 else None
    if channel == Channel.WHATSAPP:
        from apps.whatsapp.services import normalize_phone

        return normalize_phone(raw)
    return None


def latest(channel: str, address: str) -> MarketingConsent | None:
    return (
        MarketingConsent.objects.filter(channel=channel, address=address)
        .order_by("-created_at", "-id")
        .first()
    )


def is_opted_in(channel: str, raw: Any) -> bool:
    address = normalize(channel, raw)
    if address is None:
        return False
    entry = latest(channel, address)
    return bool(entry and entry.granted)


def record(
    channel: str,
    raw: Any,
    granted: bool,
    source: str,
    *,
    customer: User | None = None,
    request: Any = None,
) -> MarketingConsent | None:
    """Append a choice. Returns None when the address is not usable; the current entry when
    the choice is unchanged."""
    address = normalize(channel, raw)
    if address is None:
        return None
    current = latest(channel, address)
    if current is not None and current.granted == granted:
        if customer is not None and current.customer_id is None:
            current.customer = customer
            current.save(update_fields=["customer", "updated_at"])
        return current
    if customer is None and current is not None:
        customer = current.customer  # a STOP reply: keep the link to the customer
    ip = client_ip(request) if request is not None else None
    agent = request.META.get("HTTP_USER_AGENT", "")[:300] if request is not None else ""
    return MarketingConsent.objects.create(
        channel=channel,
        address=address,
        customer=customer,
        granted=granted,
        source=source,
        ip_address=ip,
        user_agent=agent,
    )


def _email_choice() -> Subquery:
    """For a User queryset: the latest email choice for the user's email (None if never)."""
    return Subquery(
        MarketingConsent.objects.filter(channel=Channel.EMAIL, address=OuterRef("email"))
        .order_by("-created_at", "-id")
        .values("granted")[:1]
    )


def _whatsapp_choice() -> Subquery:
    return Subquery(
        MarketingConsent.objects.filter(channel=Channel.WHATSAPP, customer=OuterRef("pk"))
        .order_by("-created_at", "-id")
        .values("granted")[:1]
    )


def email_opted_out_customers() -> QuerySet[User]:
    """Customers whose latest email choice is "no" (cart reminders and point notices skip them)."""
    return (
        User.objects.filter(principal_type=PrincipalType.CUSTOMER)
        .annotate(_email=_email_choice())
        .filter(_email=False)
        .values("pk")
    )


def _whatsapp_number(customer: User) -> str:
    entry = (
        MarketingConsent.objects.filter(channel=Channel.WHATSAPP, customer=customer)
        .order_by("-created_at", "-id")
        .first()
    )
    if entry is not None:
        return entry.address
    from apps.whatsapp.services import customer_choice

    return normalize(Channel.WHATSAPP, customer_choice(customer)["phone"]) or ""


def preferences(customer: User) -> dict[str, Any]:
    offered = whatsapp_offered()
    number = _whatsapp_number(customer) if offered else ""
    entry = latest(Channel.WHATSAPP, number) if number else None
    return {
        "email": is_opted_in(Channel.EMAIL, customer.email),
        "email_address": customer.email,
        "whatsapp_offered": offered,
        "whatsapp": bool(entry and entry.granted),
        "whatsapp_number": f"+{number}" if number else "",
    }


def update_preferences(customer: User, data: dict[str, Any], request: Any = None) -> dict:
    if not enabled():
        raise CampaignError("not_available", "This store does not send offers.", 404)
    errors: dict[str, str] = {}
    for key in ("email", "whatsapp"):
        if key in data and not isinstance(data[key], bool):
            errors[key] = "Must be true or false."
    if errors:
        raise CampaignError("invalid", "Check the highlighted fields.", 400, errors)
    if "email" in data:
        record(
            Channel.EMAIL,
            customer.email,
            data["email"],
            S.ACCOUNT,
            customer=customer,
            request=request,
        )
    if "whatsapp" in data:
        if not whatsapp_offered():
            raise CampaignError("not_offered", "This store does not send offers on WhatsApp.", 409)
        raw = data.get("whatsapp_number") or _whatsapp_number(customer)
        if normalize(Channel.WHATSAPP, raw) is None:
            raise CampaignError(
                "invalid",
                "Enter your WhatsApp number.",
                400,
                {"whatsapp_number": "Enter a mobile number like 98765 43210 or +44 7700 900123."},
            )
        old = _whatsapp_number(customer)
        new = normalize(Channel.WHATSAPP, raw)
        if old and old != new:
            record(Channel.WHATSAPP, old, False, S.ACCOUNT, customer=customer, request=request)
        record(
            Channel.WHATSAPP, raw, data["whatsapp"], S.ACCOUNT, customer=customer, request=request
        )
    return preferences(customer)


def from_checkout(order: Any, data: dict[str, Any], request: Any = None) -> None:
    """The shopper ticked "Email me offers" / "WhatsApp me offers" (never ticked by default).
    An unticked box records nothing: not asking is not a "no"."""
    if not enabled():
        return
    customer = order.customer if order.customer_id else None
    if data.get("marketing_email") is True:
        record(Channel.EMAIL, order.email, True, S.CHECKOUT, customer=customer, request=request)
    if data.get("marketing_whatsapp") is True and whatsapp_offered():
        record(Channel.WHATSAPP, order.phone, True, S.CHECKOUT, customer=customer, request=request)


def on_newsletter(email: str, request: Any = None) -> None:
    customer = User.objects.filter(
        principal_type=PrincipalType.CUSTOMER, email=normalize(Channel.EMAIL, email) or ""
    ).first()
    record(Channel.EMAIL, email, True, S.NEWSLETTER, customer=customer, request=request)


def on_unsubscribe(customer: User, request: Any = None) -> None:
    record(Channel.EMAIL, customer.email, False, S.UNSUBSCRIBE, customer=customer, request=request)


def on_whatsapp_stop(number: str) -> None:
    record(Channel.WHATSAPP, number, False, S.REPLY)


def forget(customer: User) -> None:
    """Account deletion: remove the customer's consent history (it holds their addresses)."""
    MarketingConsent.objects.filter(Q(customer=customer) | Q(address=customer.email)).delete()


# --- audience --------------------------------------------------------------------------------


def _latest_ids(channel: str) -> QuerySet:
    return (
        MarketingConsent.objects.filter(channel=channel)
        .order_by("address", "-created_at", "-id")
        .distinct("address")
        .values("id")
    )


def counts() -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for channel in Channel.values:
        rows = dict(
            MarketingConsent.objects.filter(id__in=Subquery(_latest_ids(channel)))
            .values_list("granted")
            .annotate(n=Count("id"))
        )
        out[channel] = {"opted_in": rows.get(True, 0), "opted_out": rows.get(False, 0)}
    return out


def history(term: str) -> QuerySet[MarketingConsent]:
    term = term.strip().lower()
    qs = MarketingConsent.objects.select_related("customer")
    if term:
        digits = "".join(c for c in term if c.isdigit())
        q = Q(address__icontains=term) | Q(customer__email__icontains=term)
        if len(digits) >= 6:
            q |= Q(address__contains=digits[-10:])
        qs = qs.filter(q)
    return qs.order_by("-created_at", "-id")


def email_opt_ins() -> QuerySet[MarketingConsent]:
    """The latest email choice per address, where it is "yes" (for the export)."""
    return (
        MarketingConsent.objects.filter(id__in=Subquery(_latest_ids(Channel.EMAIL)), granted=True)
        .select_related("customer")
        .order_by("address")
    )


# --- segments --------------------------------------------------------------------------------

RULES: dict[str, str] = {
    "orders_count": "Number of orders",
    "total_spent": "Total spent",
    "last_order": "Last order",
    "bought": "Bought a product or category",
    "location": "City or state",
    "points": "Loyalty points",
    "signed_up": "Signed up",
    "consent": "Agreed to offers",
}
RULE_CHOICES = list(RULES.items())
_COUNTED = ("cancelled", "pending_payment")


def _int(value: Any, field: str, errors: dict[str, str], low: int, high: int) -> int:
    try:
        n = int(str(value)) if not isinstance(value, bool) else low - 1
    except (TypeError, ValueError):
        n = low - 1
    if not low <= n <= high:
        errors[field] = f"Use a whole number from {low} to {high}."
    return n


def clean_rules(raw: Any) -> list[dict[str, Any]]:
    """Validate segment rules. Raises CampaignError with per-rule field errors (``rules.N``)."""
    if not isinstance(raw, list):
        raise CampaignError("invalid", "Rules must be a list.", 400, {"rules": "Must be a list."})
    if len(raw) > MAX_RULES:
        raise CampaignError(
            "invalid", "Too many rules.", 400, {"rules": f"At most {MAX_RULES} rules."}
        )
    out: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    for i, rule in enumerate(raw):
        key = f"rules.{i}"
        e: dict[str, str] = {}
        kind = rule.get("rule") if isinstance(rule, dict) else None
        if kind not in RULES:
            errors[key] = "Choose a rule."
            continue
        r: dict[str, Any] = {"rule": kind}
        if kind in ("orders_count", "total_spent"):
            op = rule.get("op")
            if op not in ("gte", "lte"):
                e["op"] = "Choose at least or at most."
            r["op"] = op
            if kind == "orders_count":
                r["value"] = _int(rule.get("value"), "value", e, 0, 100000)
            else:
                try:
                    v = Decimal(str(rule.get("value"))).quantize(Decimal("0.01"))
                    if not v.is_finite() or v < 0 or v > Decimal("100000000"):
                        raise InvalidOperation
                    r["value"] = str(v)
                except (InvalidOperation, ValueError, TypeError):
                    e["value"] = "Enter an amount."
        elif kind == "last_order":
            op = rule.get("op")
            if op not in ("within", "not_within"):
                e["op"] = "Choose within or more than."
            r["op"] = op
            r["days"] = _int(rule.get("days"), "days", e, 1, 3650)
        elif kind == "signed_up":
            r["days"] = _int(rule.get("days"), "days", e, 1, 3650)
        elif kind == "bought":
            from apps.catalog.models import Category, Product

            products = [str(x) for x in (rule.get("product_ids") or []) if isinstance(x, str)]
            categories = [str(x) for x in (rule.get("category_ids") or []) if isinstance(x, str)]
            if not products and not categories:
                e["product_ids"] = "Choose at least one product or category."
            try:
                found_p = Product.objects.filter(pk__in=products).count()
                found_c = Category.objects.filter(pk__in=categories).count()
            except Exception:
                found_p = found_c = -1
            if found_p != len(products) or found_c != len(categories):
                e["product_ids"] = "A chosen product or category no longer exists."
            r["product_ids"], r["category_ids"] = products[:50], categories[:50]
        elif kind == "location":
            field = rule.get("field")
            if field not in ("city", "state"):
                e["field"] = "Choose city or state."
            values = [
                str(v).strip()[:80]
                for v in (rule.get("values") or [])
                if isinstance(v, str) and v.strip()
            ]
            if not values:
                e["values"] = "Enter at least one place."
            r["field"], r["values"] = field, values[:50]
        elif kind == "points":
            if not isinstance(rule.get("has"), bool):
                e["has"] = "Choose has points or has none."
            r["has"] = rule.get("has")
        elif kind == "consent":
            if rule.get("channel") not in Channel.values:
                e["channel"] = "Choose email or WhatsApp."
            r["channel"] = rule.get("channel")
        for k, v in e.items():
            errors[f"{key}.{k}"] = v
        out.append(r)
    if errors:
        raise CampaignError("invalid", "Check the highlighted rules.", 400, errors)
    return out


def audience(rules: list[dict[str, Any]], now: Any = None) -> QuerySet[User]:
    """Active customers matching every rule. ``rules`` must already be clean."""
    from apps.orders.models import Order, OrderLine

    now = now or timezone.now()
    counted = Q(orders__status__in=_COUNTED) | Q(orders__channel=Order.Channel.GIFT_CARD)
    qs = User.objects.filter(principal_type=PrincipalType.CUSTOMER, status=User.Status.ACTIVE)
    real_orders = Order.objects.filter(customer=OuterRef("pk")).exclude(
        Q(status__in=_COUNTED) | Q(channel=Order.Channel.GIFT_CARD)
    )
    for r in rules:
        kind = r["rule"]
        if kind == "orders_count":
            qs = qs.annotate(_orders=Count("orders", filter=~counted, distinct=True))
            qs = qs.filter(**{f"_orders__{r['op']}": r["value"]})
        elif kind == "total_spent":
            spent = Coalesce(
                Subquery(
                    real_orders.values("customer")
                    .annotate(s=Sum(F("total") - F("refunded_total") - F("cancelled_total")))
                    .values("s")[:1],
                    output_field=DecimalField(max_digits=14, decimal_places=2),
                ),
                Value(Decimal("0")),
                output_field=DecimalField(max_digits=14, decimal_places=2),
            )
            qs = qs.annotate(_spent=spent).filter(**{f"_spent__{r['op']}": Decimal(r["value"])})
        elif kind == "last_order":
            since = now - timedelta(days=r["days"])
            last = Subquery(
                real_orders.values("customer").annotate(m=Max("created_at")).values("m")[:1]
            )
            qs = qs.annotate(_last=last)
            qs = qs.filter(_last__gte=since) if r["op"] == "within" else qs.filter(_last__lt=since)
        elif kind == "signed_up":
            qs = qs.filter(created_at__gte=now - timedelta(days=r["days"]))
        elif kind == "bought":
            lines = OrderLine.objects.filter(
                order__customer=OuterRef("pk"),
            ).exclude(Q(order__status__in=_COUNTED))
            match = Q()
            if r["product_ids"]:
                match |= Q(product_id__in=r["product_ids"])
            if r["category_ids"]:
                match |= Q(product__category_links__category_id__in=r["category_ids"])
            qs = qs.filter(Exists(lines.filter(match)))
        elif kind == "location":
            from apps.customers.models import Address

            field = r["field"]
            saved = Q()
            shipped = Q()
            for v in r["values"]:
                saved |= Q(**{f"{field}__iexact": v})
                shipped |= Q(**{f"shipping_address__{field}__iexact": v})
            qs = qs.filter(
                Exists(Address.objects.filter(saved, customer=OuterRef("pk")))
                | Exists(real_orders.filter(shipped))
            )
        elif kind == "points":
            from apps.loyalty.models import LoyaltyAccount

            has = Exists(LoyaltyAccount.objects.filter(customer=OuterRef("pk"), balance__gt=0))
            qs = qs.filter(has) if r["has"] else qs.exclude(has)
        elif kind == "consent":
            if r["channel"] == Channel.EMAIL:
                qs = qs.annotate(_email=_email_choice()).filter(_email=True)
            else:
                qs = qs.annotate(_wa=_whatsapp_choice()).filter(_wa=True)
    return qs


def preview(rules_raw: Any) -> dict[str, Any]:
    rules = clean_rules(rules_raw)
    qs = audience(rules)
    return {"count": qs.count(), "sample": list(qs.order_by("email")[:10])}


def save_segment(actor: User, data: dict[str, Any], segment: Segment | None = None) -> Segment:
    name = str(data.get("name") or "").strip()[:120]
    errors: dict[str, str] = {}
    if not name and (segment is None or "name" in data):
        errors["name"] = "Give the segment a name."
    elif (
        name and Segment.objects.filter(name=name).exclude(pk=getattr(segment, "pk", None)).exists()
    ):
        errors["name"] = "Another segment has this name."
    rules = None
    if "rules" in data or segment is None:
        try:
            rules = clean_rules(data.get("rules", []))
        except CampaignError as exc:
            errors.update(exc.fields)
    if errors:
        raise CampaignError("invalid", "Check the highlighted fields.", 400, errors)
    seg = segment or Segment(created_by_id=actor.pk)
    if name:
        seg.name = name
    if rules is not None:
        seg.rules = rules
    seg.save()
    audit.record(
        "campaigns.segment_saved",
        actor=actor,
        target=seg,
        changes={"name": seg.name, "rules": seg.rules},
    )
    return seg


def delete_segment(actor: User, segment: Segment) -> None:
    if segment.campaigns.exists():
        raise CampaignError("in_use", "A campaign uses this segment, so it cannot be deleted.", 409)
    audit.record(
        "campaigns.segment_deleted", actor=actor, target=segment, changes={"name": segment.name}
    )
    segment.delete()

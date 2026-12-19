"""Gift cards (Phase 14, module ``gift_cards``).

Rules:

* A code is 16 characters from an alphabet without look-alikes (no 0/O, 1/I/L), shown as
  ``ABCD-EFGH-JKMN-PQRS``. Customers may type it with or without dashes and spaces, in any case.
* The database finds a card by ``code_hash`` = HMAC-SHA256(key, tenant id + code). The key is
  ``GIFT_CARD_CODE_KEY``, or ``SECRET_KEY`` when that is not set: changing it makes every
  existing card unfindable, so it must never change once cards exist.
* The full code is returned once, when the card is issued, and emailed to the recipient. It is
  also kept encrypted (payment key ring) so a scheduled or repeated email can be sent.
* Every change of value is a ledger entry written under the card's row lock; the database
  refuses a negative balance, so two redemptions racing for the same card cannot both win.
* A card expires at the end of its ``expires_on`` day; the daily task records the value left as
  an ``expire`` entry.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings as dj
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.gift_cards.models import CartGiftCard, GiftCard, GiftCardEntry, GiftCardSettings
from core import crypto
from core.tenant_context import require_tenant_id

log = logging.getLogger(__name__)

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 16
CENT = Decimal("0.01")
MIN_VALUE = Decimal("1.00")
MAX_VALUE = Decimal("100000.00")
E = GiftCardEntry


class GiftCardError(Exception):
    def __init__(
        self, code: str, detail: str, status: int = 400, fields: dict[str, str] | None = None
    ) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status, self.fields = code, detail, status, fields or {}


def enabled() -> bool:
    from apps.modules.services import is_module_enabled

    return is_module_enabled("gift_cards")


# --- codes -----------------------------------------------------------------------------------


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalize(raw: Any) -> str:
    """The code as stored: upper case, without spaces or dashes. '' if it cannot be a code."""
    if not isinstance(raw, str):
        return ""
    code = "".join(ch for ch in raw.upper() if ch not in " -\t")
    if len(code) != CODE_LENGTH or any(ch not in ALPHABET for ch in code):
        return ""
    return code


def display(code: str) -> str:
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


def code_hash(code: str, tenant_id: Any = None) -> str:
    key = (dj.GIFT_CARD_CODE_KEY or dj.SECRET_KEY).encode()
    tid = tenant_id or require_tenant_id()
    return hmac.new(key, f"gift-card:{tid}:{code}".encode(), hashlib.sha256).hexdigest()


def _encrypt(code: str) -> str:
    return crypto.fernet("payment").encrypt(code.encode()).decode()


def reveal(card: GiftCard) -> str:
    """The card's full code, for its email only."""
    return crypto.fernet("payment").decrypt(card.code_enc.encode()).decode()


def find(raw: Any, *, lock: bool = False) -> GiftCard | None:
    code = normalize(raw)
    if not code:
        return None
    qs = GiftCard.objects.filter(code_hash=code_hash(code))
    if lock:
        qs = qs.select_for_update()
    return qs.first()


# --- settings --------------------------------------------------------------------------------


def get_settings() -> GiftCardSettings:
    s = GiftCardSettings.objects.first()
    if s is None:
        try:
            with transaction.atomic():
                s = GiftCardSettings.objects.create()
        except IntegrityError:
            s = GiftCardSettings.objects.get()
    return s


MAX_PRESETS = 6


def public_settings(s: GiftCardSettings) -> dict[str, Any]:
    return {
        "validity_months": s.validity_months,
        "sell_online": s.sell_online,
        "preset_amounts": [str(Decimal(str(a)).quantize(CENT)) for a in s.preset_amounts],
        "allow_custom": s.allow_custom,
        "custom_min": s.custom_min,
        "custom_max": s.custom_max,
    }


@transaction.atomic
def update_settings(actor: User, data: dict[str, Any]) -> GiftCardSettings:
    s = GiftCardSettings.objects.select_for_update().get(pk=get_settings().pk)
    errors: dict[str, str] = {}
    if "validity_months" in data:
        raw = data["validity_months"]
        try:
            months = int(str(raw)) if not isinstance(raw, bool) else -1
        except (TypeError, ValueError):
            months = -1
        if months < 12 or months > 120:
            errors["validity_months"] = "Use a whole number of months from 12 to 120."
        else:
            s.validity_months = months
    for flag in ("sell_online", "allow_custom"):
        if flag in data:
            if not isinstance(data[flag], bool):
                errors[flag] = "Must be true or false."
            else:
                setattr(s, flag, data[flag])
    if "preset_amounts" in data:
        raw = data["preset_amounts"]
        sub_errors: dict[str, str] = {}
        values = (
            [_money(v, "preset_amounts", sub_errors) for v in raw] if isinstance(raw, list) else []
        )
        if not isinstance(raw, list) or len(raw) > MAX_PRESETS or sub_errors:
            errors["preset_amounts"] = (
                f"Give up to {MAX_PRESETS} amounts, each from ₹{MIN_VALUE:,.0f} to "
                f"₹{MAX_VALUE:,.0f}."
            )
        else:
            s.preset_amounts = sorted(
                {int(v) if v == v.to_integral() else float(v) for v in values}
            )
    for field in ("custom_min", "custom_max"):
        if field in data:
            value = _money(data[field], field, errors)
            if value is not None:
                setattr(s, field, value)
    if not errors and s.custom_min > s.custom_max:
        errors["custom_max"] = "The largest amount must be at least the smallest."
    if not errors and s.sell_online and not s.preset_amounts and not s.allow_custom:
        errors["preset_amounts"] = "Offer at least one amount, or allow any amount."
    if errors:
        raise GiftCardError("invalid", "Check the highlighted fields.", 400, errors)
    s.save()
    audit.record(
        "gift_cards.settings.update",
        actor=actor,
        target=s,
        changes={k: str(v) for k, v in public_settings(s).items()},
    )
    return s


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, monthrange(year, month)[1]))


# --- validation helpers ----------------------------------------------------------------------


def _money(raw: Any, field: str, errors: dict[str, str], *, signed: bool = False) -> Any:
    try:
        value = Decimal(str(raw)).quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        errors[field] = "Enter an amount in rupees."
        return None
    if isinstance(raw, bool) or not value.is_finite():
        errors[field] = "Enter an amount in rupees."
        return None
    low = -MAX_VALUE if signed else MIN_VALUE
    if value < low or value > MAX_VALUE or (signed and value == 0):
        errors[field] = (
            f"Use an amount from -₹{MAX_VALUE:,.0f} to ₹{MAX_VALUE:,.0f}, not 0."
            if signed
            else f"Use an amount from ₹{MIN_VALUE:,.0f} to ₹{MAX_VALUE:,.0f}."
        )
        return None
    return value


def _text(raw: Any, limit: int) -> str:
    return (raw if isinstance(raw, str) else "").strip()[:limit]


def _when(raw: Any, errors: dict[str, str]) -> datetime | None:
    if raw in (None, ""):
        return None
    if isinstance(raw, datetime):
        value = raw
    else:
        from django.utils.dateparse import parse_date, parse_datetime

        try:
            value = parse_datetime(str(raw))
            if value is None and parse_date(str(raw)) is not None:
                d = parse_date(str(raw))
                assert d is not None
                value = datetime(d.year, d.month, d.day, 9, 0)  # 9 am on that day
        except ValueError:
            value = None
    if value is None:
        errors["send_at"] = "Enter a date (and time) to send it."
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    if value > timezone.now() + timedelta(days=366):
        errors["send_at"] = "Choose a send date within a year."
        return None
    return value if value > timezone.now() else None


# --- issuing ---------------------------------------------------------------------------------


def _entry(
    card: GiftCard,
    kind: str,
    amount: Decimal,
    *,
    order: Any = None,
    note: str = "",
    actor: User | None = None,
) -> GiftCardEntry:
    return GiftCardEntry.objects.create(
        card=card,
        kind=kind,
        amount=amount,
        balance_after=card.balance,
        order=order,
        note=note[:200],
        created_by_id=getattr(actor, "pk", None),
    )


@transaction.atomic
def issue(
    actor: User | None,
    data: dict[str, Any],
    *,
    order: Any = None,
) -> tuple[GiftCard, str]:
    """Create a card. Returns it with its full code (shown once). The email is sent at once,
    or by the scheduled task at ``send_at``."""
    errors: dict[str, str] = {}
    amount = _money(data.get("amount"), "amount", errors)
    recipient_email = _text(data.get("recipient_email"), 254).lower()
    if recipient_email:
        try:
            validate_email(recipient_email)
        except ValidationError:
            errors["recipient_email"] = "Enter a valid email address."
    send_at = _when(data.get("send_at"), errors)
    if data.get("send_at") and not recipient_email and "send_at" not in errors:
        errors["send_at"] = "A send date needs the recipient's email."
    if errors:
        raise GiftCardError("invalid", "Check the highlighted fields.", 400, errors)
    s = get_settings()
    for _ in range(5):
        code = new_code()
        digest = code_hash(code)
        if not GiftCard.objects.filter(code_hash=digest).exists():
            break
    else:  # pragma: no cover - 31^16 codes
        raise GiftCardError("try_again", "Could not create a code. Try again.", 409)
    card = GiftCard.objects.create(
        code_hash=digest,
        last4=code[-4:],
        code_enc=_encrypt(code),
        initial_value=amount,
        balance=amount,
        expires_on=add_months(timezone.localdate(), s.validity_months),
        recipient_name=_text(data.get("recipient_name"), 120),
        recipient_email=recipient_email,
        sender_name=_text(data.get("sender_name"), 120),
        sender_email=_text(data.get("sender_email"), 254).lower(),
        message=_text(data.get("message"), 500),
        send_at=send_at,
        issued_by_id=getattr(actor, "pk", None),
        order=order,
        note=_text(data.get("note"), 200),
    )
    _entry(card, E.Kind.ISSUE, amount, order=order, note=card.note, actor=actor)
    audit.record(
        "gift_cards.card.issue",
        actor=actor,
        target=card,
        changes={"last4": card.last4, "amount": str(amount), "scheduled": bool(send_at)},
    )
    if recipient_email and send_at is None:
        _send_later(card)
    return card, code


def _send_later(card: GiftCard) -> None:
    from apps.gift_cards.tasks import send_gift_card_email

    tenant_id, card_id = str(card.tenant_id), str(card.pk)
    transaction.on_commit(lambda: send_gift_card_email.delay(tenant_id=tenant_id, card_id=card_id))


def resend(actor: User, card: GiftCard) -> None:
    if not card.recipient_email:
        raise GiftCardError("no_email", "This card has no recipient email.", 409)
    if card.status != GiftCard.Status.ACTIVE:
        raise GiftCardError("not_active", "Only an active card can be sent.", 409)
    audit.record("gift_cards.card.resend", actor=actor, target=card, changes={})
    _send_later(card)


def send_email(tenant: Any, card: GiftCard, domain: str | None) -> bool:
    """Email the card to its recipient (and tell the buyer it went). False if it cannot be
    sent (no recipient, or no longer active)."""
    from django.template.loader import render_to_string

    from apps.notifications.mail import send_store_mail

    if not card.recipient_email or card.status != GiftCard.Status.ACTIVE:
        return False
    base = f"{dj.PUBLIC_URL_SCHEME}://{domain}" if domain else ""
    context = {
        "store": tenant.name,
        "card": card,
        "code": display(reveal(card)),
        "amount": f"₹{card.balance:,.2f}",
        "expires_on": card.expires_on,
        "store_link": base,
        "balance_link": f"{base}/gift-cards/balance" if base else "",
    }
    send_store_mail(
        f"{card.sender_name or tenant.name} sent you a {context['amount']} gift card",
        render_to_string("gift_cards/gift_card.txt", context),
        [card.recipient_email],
    )
    first = card.sent_at is None
    GiftCard.objects.filter(pk=card.pk).update(sent_at=timezone.now())
    if first and card.sender_email:
        send_store_mail(
            f"Your gift card for {card.recipient_name or card.recipient_email} has been sent",
            render_to_string("gift_cards/gift_card_sent.txt", context),
            [card.sender_email],
        )
    if first:
        from apps.gift_cards.sales import on_card_sent

        on_card_sent(card)
    return True


def send_due(now: datetime | None = None) -> list[GiftCard]:
    """Scheduled cards whose time has come and that were never sent."""
    now = now or timezone.now()
    return list(
        GiftCard.objects.filter(
            status=GiftCard.Status.ACTIVE,
            send_at__lte=now,
            sent_at__isnull=True,
        ).exclude(recipient_email="")[:500]
    )


# --- changing a card -------------------------------------------------------------------------


def _locked(card: GiftCard) -> GiftCard:
    return GiftCard.objects.select_for_update().get(pk=card.pk)


def _expire_if_due(card: GiftCard, today: date) -> bool:
    """Expire a locked card that is past its date. True if it was (or already is) expired."""
    if card.status == GiftCard.Status.EXPIRED:
        return True
    if card.expires_on >= today:
        return False
    left = card.balance
    card.balance = Decimal("0.00")
    card.status = GiftCard.Status.EXPIRED
    card.save(update_fields=["balance", "status", "updated_at"])
    _entry(card, E.Kind.EXPIRE, -left, note=f"₹{left:,.2f} left at expiry")
    return True


@transaction.atomic
def set_active(actor: User, card: GiftCard, active: bool) -> GiftCard:
    card = _locked(card)
    if _expire_if_due(card, timezone.localdate()):
        raise GiftCardError("expired", "This card has expired.", 409)
    card.status = GiftCard.Status.ACTIVE if active else GiftCard.Status.DISABLED
    card.save(update_fields=["status", "updated_at"])
    audit.record(
        "gift_cards.card.enable" if active else "gift_cards.card.disable",
        actor=actor,
        target=card,
        changes={"last4": card.last4},
    )
    return card


@transaction.atomic
def adjust(actor: User, card: GiftCard, amount: Any, note: Any) -> GiftCard:
    errors: dict[str, str] = {}
    value = _money(amount, "amount", errors, signed=True)
    reason = _text(note, 200)
    if not reason:
        errors["note"] = "Give a reason."
    if errors:
        raise GiftCardError("invalid", "Check the highlighted fields.", 400, errors)
    card = _locked(card)
    if _expire_if_due(card, timezone.localdate()):
        raise GiftCardError("expired", "This card has expired.", 409)
    if card.balance + value < 0:
        raise GiftCardError(
            "insufficient",
            f"The card has only ₹{card.balance:,.2f}.",
            400,
            {"amount": f"The card has only ₹{card.balance:,.2f}."},
        )
    if card.balance + value > MAX_VALUE:
        raise GiftCardError(
            "too_much",
            f"A card can hold at most ₹{MAX_VALUE:,.0f}.",
            400,
            {"amount": f"A card can hold at most ₹{MAX_VALUE:,.0f}."},
        )
    card.balance += value
    card.save(update_fields=["balance", "updated_at"])
    _entry(card, E.Kind.ADJUST, value, note=reason, actor=actor)
    audit.record(
        "gift_cards.card.adjust",
        actor=actor,
        target=card,
        changes={"last4": card.last4, "amount": str(value), "note": reason},
    )
    return card


def usable_problem(card: GiftCard | None, today: date | None = None) -> str:
    """Why a card cannot pay ('' if it can)."""
    today = today or timezone.localdate()
    if card is None:
        return "We couldn't find a gift card with that code."
    if card.status == GiftCard.Status.DISABLED:
        return "This gift card has been disabled by the store."
    if card.status == GiftCard.Status.EXPIRED or card.expires_on < today:
        return "This gift card has expired."
    if card.balance <= 0:
        return "This gift card has no balance left."
    return ""


def redeem(
    card: GiftCard, amount: Decimal, *, order: Any = None, note: str = "", payment: Any = None
) -> GiftCard:
    """Take ``amount`` from the card. Must run inside the caller's transaction; takes the card's
    row lock, so a second redemption waits and then sees the lower balance."""
    assert transaction.get_connection().in_atomic_block, "redeem needs a transaction"
    card = _locked(card)
    _expire_if_due(card, timezone.localdate())
    problem = usable_problem(card)
    if problem:
        raise GiftCardError("card_unusable", problem, 409)
    if amount <= 0 or amount > card.balance:
        raise GiftCardError(
            "card_balance_changed",
            f"Gift card ending {card.last4} now has ₹{card.balance:,.2f}.",
            409,
        )
    card.balance -= amount
    card.save(update_fields=["balance", "updated_at"])
    entry = _entry(card, E.Kind.REDEEM, -amount, order=order, note=note)
    if payment is not None:
        GiftCardEntry.objects.filter(pk=entry.pk).update(payment=payment)
    return card


def refund_to(
    card: GiftCard, amount: Decimal, *, order: Any = None, note: str = "", actor: Any = None
) -> GiftCard:
    """Put ``amount`` back on the card (a refund of an order it paid for). The money is the
    customer's, so a refund to an expired card makes it active again for at least a month."""
    assert transaction.get_connection().in_atomic_block, "refund_to needs a transaction"
    card = _locked(card)
    card.balance += amount
    if card.status == GiftCard.Status.EXPIRED:
        card.status = GiftCard.Status.ACTIVE
        card.expires_on = max(card.expires_on, add_months(timezone.localdate(), 1))
    card.save(update_fields=["balance", "status", "expires_on", "updated_at"])
    _entry(card, E.Kind.REFUND, amount, order=order, note=note, actor=actor)
    return card


def expire_due(today: date | None = None) -> int:
    """Expire every card past its date; the value left is recorded on the ledger."""
    today = today or timezone.localdate()
    done = 0
    ids = list(
        GiftCard.objects.filter(
            status__in=[GiftCard.Status.ACTIVE, GiftCard.Status.DISABLED],
            expires_on__lt=today,
        ).values_list("pk", flat=True)[:2000]
    )
    for pk in ids:
        with transaction.atomic():
            card = GiftCard.objects.select_for_update().get(pk=pk)
            if card.status != GiftCard.Status.EXPIRED and _expire_if_due(card, today):
                done += 1
    return done


def refund_payment(payment: Any, amount: Decimal, reason: str, actor: Any = None) -> GiftCard:
    """Put a refund of a gift card payment back on the card that made it."""
    entry = (
        GiftCardEntry.objects.select_related("card")
        .filter(payment=payment, kind=E.Kind.REDEEM)
        .first()
    )
    if entry is None:  # pragma: no cover - every gift card payment has its redeem entry
        raise GiftCardError("not_found", "The gift card of this payment was not found.", 409)
    note = f"{reason} (order {payment.order.number})"[:200]
    return refund_to(entry.card, amount, order=payment.order, note=note, actor=actor)


# --- paying with cards (checkout) ------------------------------------------------------------

MAX_CARDS_PER_CART = 5
CART_FAILURES_PER_HOUR = 5


@dataclass
class Applied:
    card: GiftCard
    amount: Decimal
    problem: str


def _failures_key(cart: Any) -> str:
    return f"gift-card-fail:{cart.pk}"


def add_to_cart(cart: Any, raw: Any, ip: str = "") -> GiftCard:
    """Apply a card to the cart by its code. Wrong codes are counted per cart as well as per IP
    address (the view's throttle), so a code cannot be guessed from one cart."""
    from django.core.cache import cache

    key = _failures_key(cart)
    if (cache.get(key) or 0) >= CART_FAILURES_PER_HOUR:
        raise GiftCardError(
            "too_many_attempts", "Too many wrong codes. Please try again in an hour.", 429
        )
    card = find(raw)
    problem = usable_problem(card)
    if card is None or problem:
        if card is None:
            cache.set(key, (cache.get(key) or 0) + 1, 3600)
            log.warning(
                "gift card code rejected at checkout tenant=%s ip=%s cart=%s",
                require_tenant_id(),
                ip or "-",
                cart.pk,
            )
        raise GiftCardError("card_unusable", problem, 400, {"code": problem})
    if CartGiftCard.objects.filter(cart=cart, card=card).exists():
        return card
    if CartGiftCard.objects.filter(cart=cart).count() >= MAX_CARDS_PER_CART:
        raise GiftCardError(
            "too_many_cards",
            f"Use up to {MAX_CARDS_PER_CART} gift cards on one order.",
            400,
            {"code": f"Use up to {MAX_CARDS_PER_CART} gift cards on one order."},
        )
    CartGiftCard.objects.create(cart=cart, card=card)
    return card


def remove_from_cart(cart: Any, card_id: Any) -> None:
    CartGiftCard.objects.filter(cart=cart, card_id=card_id).delete()


def clear_cart(cart: Any) -> None:
    CartGiftCard.objects.filter(cart=cart).delete()


def for_cart(cart: Any, due: Decimal) -> list[Applied]:
    """The cart's cards with what each pays, the earliest expiry first, never more than
    ``due``. A card that cannot be used pays nothing and says why."""
    if not enabled() or cart.pk is None:
        return []
    today = timezone.localdate()
    cards = [
        cg.card
        for cg in CartGiftCard.objects.filter(cart=cart)
        .select_related("card")
        .order_by("card__expires_on", "created_at")
    ]
    out: list[Applied] = []
    left = max(due, Decimal("0.00"))
    for card in cards:
        problem = usable_problem(card, today)
        take = Decimal("0.00") if problem else min(card.balance, left)
        left -= take
        out.append(Applied(card, take, problem))
    return out


def pay_order(order: Any, applied: list[Applied]) -> Decimal:
    """Charge the cards for a new order, in the checkout transaction: one paid ``gift_card``
    payment per card, each taken under the card's row lock. Returns the total charged."""
    from apps.payments.models import Payment

    total = Decimal("0.00")
    now = timezone.now()
    for a in applied:
        if a.problem:
            raise GiftCardError(
                "card_unusable",
                f"Gift card ending {a.card.last4} can no longer be used: {a.problem} "
                "Remove it to continue.",
                409,
            )
        if a.amount <= 0:
            continue
        payment = Payment.objects.create(
            order=order,
            method=Payment.Method.GIFT_CARD,
            status=Payment.Status.PAID,
            amount=a.amount,
            currency=order.currency,
            provider_payment_id=a.card.last4,
            paid_at=now,
        )
        redeem(a.card, a.amount, order=order, note=f"Order {order.number}", payment=payment)
        total += a.amount
    return total


# --- reading ---------------------------------------------------------------------------------


@dataclass
class Balance:
    last4: str
    balance: Decimal
    currency: str
    expires_on: date
    status: str
    problem: str


def check_balance(raw: Any, ip: str = "") -> Balance | None:
    """The storefront balance check. Failures are logged (never the code)."""
    card = find(raw)
    if card is None:
        log.warning(
            "gift card balance check failed tenant=%s ip=%s shape_ok=%s",
            require_tenant_id(),
            ip or "-",
            bool(normalize(raw)),
        )
        return None
    today = timezone.localdate()
    expired = card.status == GiftCard.Status.EXPIRED or card.expires_on < today
    return Balance(
        last4=card.last4,
        balance=Decimal("0.00") if expired else card.balance,
        currency=card.currency,
        expires_on=card.expires_on,
        status=GiftCard.Status.EXPIRED if expired else card.status,
        problem=usable_problem(card, today),
    )


def cards(search: str = "", status: str = "") -> Any:
    qs = GiftCard.objects.all()
    if status in GiftCard.Status.values:
        qs = qs.filter(status=status)
    term = search.strip()
    if term:
        code = normalize(term)
        if code:
            qs = qs.filter(code_hash=code_hash(code))
        else:
            qs = qs.filter(
                Q(last4__iexact=term[-4:].upper())
                | Q(recipient_email__icontains=term)
                | Q(recipient_name__icontains=term)
            )
    return qs.order_by("-created_at")


def totals() -> dict[str, Any]:
    active = GiftCard.objects.filter(status=GiftCard.Status.ACTIVE)
    return {
        "active_count": active.count(),
        "outstanding": active.aggregate(v=Sum("balance"))["v"] or Decimal("0.00"),
    }

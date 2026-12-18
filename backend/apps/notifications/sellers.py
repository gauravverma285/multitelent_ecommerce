"""Seller notifications: a push to the seller app and an email for each event that matters to a
seller.

* New order to accept, order cancelled, payout recorded, product approved or rejected: push and
  email, each switchable by the seller (``seller_orders`` / ``email_seller_orders`` and so on).
* Account rejected, suspended or reinstated: always emailed (the approval email is the
  invitation to set a password, sent by ``approve_seller``).
* Both are queued after the transaction commits; ``PushLog`` keys make every event go out at
  most once per channel, so retries and repeated triggers are harmless.
"""

from __future__ import annotations

from typing import Any

from django.db import transaction

from apps.notifications import push
from apps.notifications.models import DeviceToken
from core.tenant_context import current_tenant


def _email(seller: Any, category: str, key: str, subject: str, body: str) -> None:
    tenant = current_tenant()
    if tenant is None:
        return
    from apps.notifications.tasks import send_seller_email

    payload = {
        "tenant_id": str(tenant.pk),
        "seller_id": str(seller.pk),
        "category": category,
        "key": f"mail:{key}"[:120],
        "subject": subject[:150],
        "body": body,
    }
    transaction.on_commit(lambda: send_seller_email.delay(**payload))


def _push(seller: Any, category: str, key: str, body: str, data: dict[str, str]) -> None:
    if seller.user_id:
        push.notify(
            user_id=seller.user_id,
            app=DeviceToken.App.SELLER,
            category=category,
            key=key,
            body=body,
            data=data,
        )


def _signoff(text: str) -> str:
    tenant = current_tenant()
    store = tenant.name if tenant else "the store"
    return f"Hello,\n\n{text}\n\nOpen the seller app for details.\n\n{store}\n"


def new_order(seller_order: Any) -> None:
    seller = seller_order.seller
    key = f"seller-order:{seller_order.pk}"
    _push(
        seller,
        "seller_orders",
        key,
        f"New order {seller_order.number} to accept.",
        {"type": "seller_order", "id": str(seller_order.pk)},
    )
    lines = seller_order.order.lines.filter(seller_id=seller.pk).order_by("created_at")
    items = "\n".join(f"- {ln.quantity} x {ln.product_name}" for ln in lines)
    _email(
        seller,
        "seller_orders",
        key,
        f"New order {seller_order.number} to accept",
        _signoff(
            f"You have a new order, {seller_order.number}, worth {seller_order.subtotal}.\n\n"
            f"{items}\n\nPlease accept or reject it."
        ),
    )


def order_cancelled(seller_order: Any) -> None:
    seller = seller_order.seller
    key = f"seller-order:{seller_order.pk}:cancelled"
    text = f"Order {seller_order.number} was cancelled. Do not ship it."
    _push(seller, "seller_orders", key, text, {"type": "seller_order", "id": str(seller_order.pk)})
    _email(
        seller,
        "seller_orders",
        key,
        f"Order {seller_order.number} was cancelled",
        _signoff(
            f"Order {seller_order.number} was cancelled. Do not ship it; if you have already "
            "packed it, put the items back in stock."
        ),
    )


def payout(payout: Any) -> None:
    seller = payout.seller
    key = f"payout:{payout.pk}"
    text = f"Payout of {payout.amount} recorded (reference {payout.reference})."
    _push(seller, "payouts", key, text, {"type": "payout", "id": str(payout.pk)})
    note = f"\n\nNote: {payout.note}" if payout.note else ""
    _email(
        seller,
        "payouts",
        key,
        f"Payout of {payout.amount} recorded",
        _signoff(
            f"A payout of {payout.amount} was recorded for you, "
            f"bank reference {payout.reference}.{note}"
        ),
    )


def payout_returned(payout: Any) -> None:
    """An automatic payout failed, was reversed or cancelled by RazorpayX: the money is back."""
    seller = payout.seller
    key = f"payout:{payout.pk}:{payout.status}"
    status = payout.get_status_display().lower()
    text = f"Payout of {payout.amount} {status}; the amount is back in your balance."
    _push(seller, "payouts", key, text, {"type": "payout", "id": str(payout.pk)})
    reason = f"\n\nReason: {payout.failure_reason}" if payout.failure_reason else ""
    _email(
        seller,
        "payouts",
        key,
        f"Payout of {payout.amount} {status}",
        _signoff(
            f"Your payout of {payout.amount} was {status} and the amount is back in your "
            f"available balance.{reason}\n\nCheck your payout details in the seller app."
        ),
    )


def payout_details_changed(seller: Any) -> None:
    """Always emailed: a change of where money goes must never pass unnoticed."""
    key = f"payout-details:{seller.pk}:{seller.payout_details_changed_at.timestamp():.0f}"
    _email(
        seller,
        "",
        key,
        "Your payout details were changed",
        _signoff(
            "The bank account or UPI id your payouts go to was changed in the seller app. "
            "If you did not make this change, contact the store immediately."
        ),
    )


def product_reviewed(product: Any) -> None:
    seller = product.seller
    if seller is None:
        return
    approved = product.approval_status == "approved"
    key = f"product:{product.pk}:{product.approval_status}:{product.updated_at.timestamp():.0f}"
    if approved:
        text = f"{product.name} is approved and can be sold."
    else:
        reason = f" Reason: {product.rejection_reason}" if product.rejection_reason else ""
        text = f"{product.name} was not approved.{reason}"
    _push(seller, "products", key, text[:240], {"type": "product", "id": str(product.pk)})
    _email(
        seller,
        "products",
        key,
        f"{product.name} is approved" if approved else f"{product.name} was not approved",
        _signoff(text + ("" if approved else "\n\nYou can edit the product and submit it again.")),
    )


_STATUS_TEXT = {
    "rejected": (
        "Your seller application was not approved",
        "Your application to sell on {store} was not approved.",
    ),
    "suspended": (
        "Your seller account is suspended",
        "Your seller account at {store} is suspended. You cannot sign in to the seller app "
        "until it is reinstated. Contact the store if you have questions.",
    ),
    "approved": (
        "Your seller account is active again",
        "Your seller account at {store} is active again. You can sign in and sell.",
    ),
}


def account_status(seller: Any, status: str, reason: str = "") -> None:
    """Rejected, suspended or reinstated (always emailed; no push, the seller may be signed out)."""
    if status not in _STATUS_TEXT:
        return
    tenant = current_tenant()
    subject, text = _STATUS_TEXT[status]
    text = text.format(store=tenant.name if tenant else "the store")
    if reason:
        text += f"\n\nReason: {reason}"
    key = f"seller:{seller.pk}:{status}:{seller.updated_at.timestamp():.0f}"
    _email(seller, "", key, subject, _signoff(text))

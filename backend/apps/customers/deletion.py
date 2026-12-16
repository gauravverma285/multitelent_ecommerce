"""Customer account deletion (Google Play and DPDP Act: a person can delete their account).

The account row stays, emptied, so the orders that point at it keep working: tax law needs order
records (the invoice, the shipping address on it, the amounts) for years. Everything else that
belongs to the person goes:

- name, email and phone on the account (the email becomes an unusable placeholder, so the person
  can sign up again later with the same address);
- password, MFA secrets, sessions and one-time tokens (every token is revoked);
- address book, wishlist, recently viewed, cart, device push tokens, notification and
  marketing preferences;
- product and seller reviews they wrote.
"""

from __future__ import annotations

from django.db import transaction
from django.http import HttpRequest

from apps.accounts.models import (
    AuthSession,
    MfaRecoveryCode,
    OneTimeToken,
    PrincipalType,
    User,
)
from apps.accounts.sessions import revoke_all_for_user
from apps.audit import services as audit

DELETED_EMAIL_DOMAIN = "deleted.invalid"


class AccountDeletionError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def deleted_email(user: User) -> str:
    return f"deleted-{user.pk.hex}@{DELETED_EMAIL_DOMAIN}"


@transaction.atomic
def delete_customer_account(user: User, password: str, request: HttpRequest | None = None) -> None:
    """Erase a customer's personal data. Runs in the customer's tenant context."""
    if user.principal_type != PrincipalType.CUSTOMER:
        raise AccountDeletionError("not_a_customer", "Only shopper accounts can be deleted here.")
    if not user.check_password(password):
        raise AccountDeletionError("invalid_credentials", "Password is incorrect.")

    from apps.customers.models import Address, RecentlyViewed, WishlistItem
    from apps.marketplace.models import SellerReview
    from apps.notifications.models import DeviceToken, NotificationPreference
    from apps.orders.models import Cart, Review
    from apps.promotions.models import MarketingOptOut

    # Audit first, while the row still says who it was; the entry carries only the id.
    audit.record("account.deleted", actor=user, target=user, request=request)

    revoke_all_for_user(user, AuthSession.RevokeReason.ACCOUNT_DELETED)
    OneTimeToken.objects.filter(user=user).delete()
    MfaRecoveryCode.objects.filter(user=user).delete()

    Address.objects.filter(customer=user).delete()
    WishlistItem.objects.filter(customer=user).delete()
    RecentlyViewed.objects.filter(customer=user).delete()
    Cart.objects.filter(customer=user).delete()
    DeviceToken.objects.filter(user=user).delete()
    NotificationPreference.objects.filter(user=user).delete()
    MarketingOptOut.objects.filter(customer=user).delete()
    Review.objects.filter(customer=user).delete()
    SellerReview.objects.filter(customer=user).delete()

    user.email = deleted_email(user)
    user.first_name = ""
    user.last_name = ""
    user.phone = ""
    user.status = User.Status.DISABLED
    user.email_verified_at = None
    user.mfa_secret = ""
    user.mfa_pending_secret = ""
    user.mfa_enabled_at = None
    user.set_unusable_password()
    user.save()

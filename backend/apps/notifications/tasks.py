"""Transactional account emails.

The raw one-time token is generated inside the task, so it never travels
through the message broker; only ids are queued.
"""

from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string

from apps.accounts.models import OneTimeToken, PrincipalType, User
from apps.accounts.services import issue_one_time_token
from apps.tenancy.models import TenantDomain
from core.tasks import TenantTask
from core.tenant_context import current_tenant

_PATHS = {
    (PrincipalType.CUSTOMER, OneTimeToken.Purpose.EMAIL_VERIFY): "/verify-email",
    (PrincipalType.CUSTOMER, OneTimeToken.Purpose.PASSWORD_RESET): "/reset-password",
    (PrincipalType.TENANT_STAFF, OneTimeToken.Purpose.EMAIL_VERIFY): "/admin/verify-email",
    (PrincipalType.TENANT_STAFF, OneTimeToken.Purpose.PASSWORD_RESET): "/admin/reset-password",
    (PrincipalType.SELLER, OneTimeToken.Purpose.PASSWORD_RESET): "/seller/reset-password",
}
_SUBJECTS = {
    OneTimeToken.Purpose.EMAIL_VERIFY: "Verify your email for {store}",
    OneTimeToken.Purpose.PASSWORD_RESET: "Reset your {store} password",
}


@shared_task(base=TenantTask, bind=True, max_retries=3, default_retry_delay=30)
def send_account_email(
    self: TenantTask, *, tenant_id: str, user_id: str, purpose: str, variant: str = ""
) -> None:
    tenant = current_tenant()
    assert tenant is not None
    user = User.objects.filter(pk=user_id).first()
    if user is None or not user.is_active:
        return
    path = _PATHS.get((user.principal_type, purpose))
    if path is None:
        return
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
        return

    # Invitations stay valid longer than a password reset.
    ttl = timedelta(hours=72) if variant == "invite" else None
    raw = issue_one_time_token(user, purpose, ttl=ttl)
    link = f"{settings.PUBLIC_URL_SCHEME}://{domain}{path}?token={raw}"
    invite = variant == "invite"
    context = {
        "store": tenant.name,
        "user": user,
        "link": link,
        "purpose": purpose,
        "invite": invite,
    }
    invite_subject = (
        "Your seller account at {store} is approved"
        if user.principal_type == PrincipalType.SELLER
        else "You're invited to manage {store}"
    )
    subject = (invite_subject if invite else _SUBJECTS[purpose]).format(store=tenant.name)
    send_mail(
        subject=subject,
        message=render_to_string("notifications/account_email.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
    )


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_platform_account_email(self, *, user_id: str, purpose: str, variant: str = "") -> None:  # type: ignore[no-untyped-def]
    """Invitation / password reset for platform staff; links point at the console host."""
    from apps.platform_ops.services import get_setting
    from core.tenant_context import platform_context

    with platform_context():
        user = User.objects.filter(pk=user_id, principal_type=PrincipalType.PLATFORM_STAFF).first()
        if user is None or not user.is_active or purpose != OneTimeToken.Purpose.PASSWORD_RESET:
            return
        invite = variant == "invite"
        raw = issue_one_time_token(user, purpose, ttl=timedelta(hours=72) if invite else None)
        console = settings.PLATFORM_CONSOLE_HOSTS[0]
        link = f"{settings.PUBLIC_URL_SCHEME}://{console}/admin/reset-password?token={raw}"
        name = str(get_setting("platform.name"))
        context = {"store": name, "user": user, "link": link, "purpose": purpose, "invite": invite}
        subject = f"You're invited to {name}" if invite else f"Reset your {name} password"
        send_mail(
            subject=subject,
            message=render_to_string("notifications/account_email.txt", context),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
        )

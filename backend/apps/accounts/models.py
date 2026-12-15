"""Identity, sessions and one-time tokens.

Identity model (ADR-0002): every non-platform user belongs to exactly one
tenant. The same email may exist independently in several tenants and, within
a tenant, once per principal type (a store owner can also shop as a customer).
Platform staff have ``tenant = NULL``.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models import Q

from core.ids import uuid7
from core.managers import TenantOptionalManager
from core.models import TenantOptionalModel


class PrincipalType(models.TextChoices):
    PLATFORM_STAFF = "platform_staff", "Platform staff"
    TENANT_STAFF = "tenant_staff", "Tenant staff"
    CUSTOMER = "customer", "Customer"
    SELLER = "seller", "Seller"  # reserved; seller onboarding ships in Phase 9


class UserManager(TenantOptionalManager):
    use_in_migrations = False

    @staticmethod
    def normalize_email(email: str) -> str:
        return (email or "").strip().lower()

    def get_by_natural_key(self, email: str) -> User:  # pragma: no cover - not used for auth
        return self.get(email=self.normalize_email(email))


class User(AbstractBaseUser, TenantOptionalModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled"

    principal_type = models.CharField(max_length=20, choices=PrincipalType.choices)
    email = models.EmailField(max_length=254)
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    # Incremented on password change / logout-all: invalidates every access token.
    token_version = models.PositiveIntegerField(default=1)
    # TOTP secrets, Fernet-encrypted (apps.accounts.mfa). Empty = not set.
    mfa_secret = models.TextField(blank=True)
    mfa_pending_secret = models.TextField(blank=True)
    mfa_enabled_at = models.DateTimeField(null=True, blank=True)

    objects: ClassVar[UserManager] = UserManager()  # type: ignore[assignment]
    unscoped: ClassVar[models.Manager] = models.Manager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    class Meta:
        db_table = "accounts_user"
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(tenant__isnull=True),
                name="uniq_platform_user_email",
            ),
            models.UniqueConstraint(
                fields=["tenant", "principal_type", "email"],
                condition=Q(tenant__isnull=False),
                name="uniq_tenant_user_email",
            ),
            models.CheckConstraint(
                condition=(
                    Q(principal_type="platform_staff", tenant__isnull=True)
                    | (~Q(principal_type="platform_staff") & Q(tenant__isnull=False))
                ),
                name="user_principal_tenant_consistency",
            ),
            models.CheckConstraint(
                condition=Q(email=models.functions.Lower("email")), name="user_email_lowercase"
            ),
        ]
        indexes = [models.Index(fields=["tenant", "principal_type", "status"])]

    def __str__(self) -> str:
        return self.email

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)

    # Django's AbstractBaseUser declares is_active = True; derive it from status.
    @property  # type: ignore[override]
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def mfa_enabled(self) -> bool:
        return self.mfa_enabled_at is not None and bool(self.mfa_secret)

    @property
    def is_platform_staff(self) -> bool:
        return self.principal_type == PrincipalType.PLATFORM_STAFF


class AuthSession(TenantOptionalModel):
    """One refresh-token generation. Rotation creates a new row in the same family."""

    class RevokeReason(models.TextChoices):
        ROTATED = "rotated", "Rotated"
        LOGOUT = "logout", "Logout"
        LOGOUT_ALL = "logout_all", "Logout all sessions"
        REUSE_DETECTED = "reuse_detected", "Refresh token reuse detected"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        ADMIN = "admin", "Revoked by administrator"
        ACCOUNT_DELETED = "account_deleted", "Account deleted"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    audience = models.CharField(max_length=20)
    family_id = models.UUIDField(default=uuid7, db_index=True)
    family_started_at = models.DateTimeField()
    refresh_token_hash = models.CharField(max_length=64, unique=True)
    user_agent = models.CharField(max_length=512, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=20, choices=RevokeReason.choices, blank=True)
    replaced_by = models.OneToOneField(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replaces"
    )

    class Meta:
        db_table = "accounts_auth_session"
        indexes = [models.Index(fields=["user", "revoked_at"])]


class OneTimeToken(TenantOptionalModel):
    class Purpose(models.TextChoices):
        EMAIL_VERIFY = "email_verify", "Email verification"
        PASSWORD_RESET = "password_reset", "Password reset"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="one_time_tokens")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_one_time_token"
        indexes = [models.Index(fields=["user", "purpose", "used_at"])]


class MfaRecoveryCode(TenantOptionalModel):
    """Single-use recovery code; only its SHA-256 is stored."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="mfa_recovery_codes")
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "accounts_mfa_recovery_code"
        constraints = [
            models.UniqueConstraint(fields=["user", "code_hash"], name="uniq_recovery_code")
        ]

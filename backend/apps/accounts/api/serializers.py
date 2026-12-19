from __future__ import annotations

from rest_framework import serializers

from apps.accounts.models import User


class TokenTransport:
    COOKIE = "cookie"
    BODY = "body"
    CHOICES = (COOKIE, BODY)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False)
    token_transport = serializers.ChoiceField(
        choices=TokenTransport.CHOICES,
        default=TokenTransport.COOKIE,
        help_text="'cookie' for browsers (HttpOnly cookies), 'body' for mobile apps.",
    )


class RegisterSerializer(LoginSerializer):
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    phone = serializers.RegexField(
        r"^\+?[0-9 ()-]{6,32}$", max_length=32, required=False, allow_blank=True
    )
    #: Phase 14: a friend's referral code (typed, or from the ``ref`` cookie set by /r/<code>).
    referral_code = serializers.CharField(max_length=20, required=False, allow_blank=True)


class RefreshSerializer(serializers.Serializer):
    refresh_token = serializers.CharField(
        max_length=512,
        required=False,
        allow_blank=True,
        help_text="Mobile clients send the refresh token here; browsers rely on the cookie.",
    )


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class PasswordResetSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=256)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=256, trim_whitespace=False)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)


class AccountDeleteSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class UserSerializer(serializers.ModelSerializer):
    email_verified = serializers.SerializerMethodField()
    mfa_enabled = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "phone",
            "principal_type",
            "email_verified",
            "mfa_enabled",
            "created_at",
        ]
        read_only_fields = fields

    def get_email_verified(self, obj: User) -> bool:
        return obj.email_verified_at is not None


class TokenResponseSerializer(serializers.Serializer):
    token_type = serializers.CharField()
    expires_in = serializers.IntegerField()
    access_token = serializers.CharField(required=False)
    refresh_token = serializers.CharField(required=False)
    user = UserSerializer()


class TenantSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    slug = serializers.CharField()
    name = serializers.CharField()


class MeSerializer(serializers.Serializer):
    user = UserSerializer()
    tenant = TenantSummarySerializer(allow_null=True)
    permissions = serializers.ListField(child=serializers.CharField())
    modules = serializers.ListField(child=serializers.CharField())


class MfaChallengeSerializer(serializers.Serializer):
    mfa_required = serializers.BooleanField(required=False)
    mfa_enrollment_required = serializers.BooleanField(required=False)
    mfa_token = serializers.CharField()
    expires_in = serializers.IntegerField()


class MfaVerifySerializer(serializers.Serializer):
    mfa_token = serializers.CharField(max_length=2048)
    code = serializers.CharField(max_length=32)
    token_transport = serializers.ChoiceField(
        choices=TokenTransport.CHOICES, default=TokenTransport.COOKIE
    )


class MfaEnrollStartSerializer(serializers.Serializer):
    mfa_token = serializers.CharField(max_length=2048, required=False, allow_blank=True)


class MfaEnrollStartResponseSerializer(serializers.Serializer):
    secret = serializers.CharField()
    otpauth_uri = serializers.CharField()


class MfaEnrollConfirmSerializer(MfaVerifySerializer):
    mfa_token = serializers.CharField(max_length=2048, required=False, allow_blank=True)


class MfaEnrollConfirmResponseSerializer(serializers.Serializer):
    recovery_codes = serializers.ListField(child=serializers.CharField())
    token_type = serializers.CharField(required=False)
    expires_in = serializers.IntegerField(required=False)
    access_token = serializers.CharField(required=False)
    refresh_token = serializers.CharField(required=False)
    user = UserSerializer(required=False)


class MfaDisableSerializer(serializers.Serializer):
    password = serializers.CharField(max_length=256, trim_whitespace=False)
    code = serializers.CharField(max_length=32)

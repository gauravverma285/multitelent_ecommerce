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


class UserSerializer(serializers.ModelSerializer):
    email_verified = serializers.SerializerMethodField()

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

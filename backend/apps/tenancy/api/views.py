from __future__ import annotations

from typing import ClassVar

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView
from apps.modules.services import enabled_module_codes
from apps.policies import services as policy_services


class BrandingSerializer(serializers.Serializer):
    store_name = serializers.CharField()
    logo_url = serializers.CharField(allow_null=True)
    primary_color = serializers.CharField()
    secondary_color = serializers.CharField()
    # Template 9: shop and account pages follow the theme's look, fonts and colours.
    background_color = serializers.CharField()
    text_color = serializers.CharField()
    heading_font = serializers.CharField()
    body_font = serializers.CharField()
    look = serializers.CharField()


class PublicTenantSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    slug = serializers.CharField()
    name = serializers.CharField()
    currency = serializers.CharField()
    locale = serializers.CharField()
    timezone = serializers.CharField()


class PolicyLinkSerializer(serializers.Serializer):
    kind = serializers.CharField()
    title = serializers.CharField()


class StoreBootstrapSerializer(serializers.Serializer):
    tenant = PublicTenantSerializer()
    branding = BrandingSerializer()
    modules = serializers.ListField(child=serializers.CharField())
    policies = PolicyLinkSerializer(many=True)


# Defaults until the store publishes a theme in the page builder.
DEFAULT_BRANDING = {
    "logo_url": None,
    "primary_color": "#111827",
    "secondary_color": "#f59e0b",
    "background_color": "#ffffff",
    "text_color": "#0a0a0a",
    "heading_font": "inter",
    "body_font": "inter",
    "look": "classic",
}


def _branding() -> dict[str, object]:
    """Published theme colors/logo when the store has published one, else defaults."""
    from apps.builder.models import Theme

    theme = Theme.objects.only("published", "published_at").first()
    if theme is None or theme.published_at is None:
        return dict(DEFAULT_BRANDING)
    t = theme.published
    d = DEFAULT_BRANDING
    return {
        "logo_url": t.get("logo") or None,
        "primary_color": t.get("primary") or d["primary_color"],
        "secondary_color": t.get("secondary") or d["secondary_color"],
        "background_color": t.get("background") or d["background_color"],
        "text_color": t.get("text") or d["text_color"],
        "heading_font": t.get("heading_font") or d["heading_font"],
        "body_font": t.get("body_font") or d["body_font"],
        "look": t.get("look") or d["look"],
    }


class StoreBootstrapView(StoreAPIView):
    """Public, cache-friendly store configuration for storefront and mobile apps."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StoreBootstrapSerializer})
    def get(self, request: Request) -> Response:
        tenant = request._request.tenant  # type: ignore[attr-defined]
        response = Response(
            {
                "tenant": {
                    "id": str(tenant.pk),
                    "slug": tenant.slug,
                    "name": tenant.name,
                    "currency": tenant.default_currency,
                    "locale": tenant.default_locale,
                    "timezone": tenant.timezone,
                },
                "branding": {"store_name": tenant.name, **_branding()},
                "modules": sorted(enabled_module_codes()),
                # Published store policies, for footer and checkout links (Phase 16).
                "policies": policy_services.public_list(),
            }
        )
        response["Cache-Control"] = "public, max-age=60"
        response["Vary"] = "Host"
        return response

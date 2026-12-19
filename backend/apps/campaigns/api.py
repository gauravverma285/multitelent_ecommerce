"""Marketing audience API: consent counts and history, segments, the opted-in export, and the
customer's own marketing preferences."""

from __future__ import annotations

import csv
import io
from typing import Any, ClassVar

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.analytics.services import safe_cell
from apps.campaigns import services
from apps.campaigns.models import Channel, MarketingConsent, Segment
from apps.modules.permissions import RequiresModule
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError


def _raise(exc: services.CampaignError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


class ChannelCountsSerializer(serializers.Serializer):
    opted_in = serializers.IntegerField()
    opted_out = serializers.IntegerField()


class AudienceCountsSerializer(serializers.Serializer):
    email = ChannelCountsSerializer()
    whatsapp = ChannelCountsSerializer()
    customers = serializers.IntegerField(help_text="Active customer accounts.")
    whatsapp_offered = serializers.BooleanField(
        help_text="WhatsApp is set up, so checkout can ask for WhatsApp offers."
    )


class ConsentEntrySerializer(serializers.ModelSerializer):
    channel_label = serializers.CharField(source="get_channel_display")
    source_label = serializers.CharField(source="get_source_display")
    customer_email = serializers.SerializerMethodField()

    class Meta:
        model = MarketingConsent
        fields = (
            "id",
            "channel",
            "channel_label",
            "address",
            "customer_id",
            "customer_email",
            "granted",
            "source",
            "source_label",
            "ip_address",
            "user_agent",
            "created_at",
        )

    def get_customer_email(self, obj: MarketingConsent) -> str:
        return obj.customer.email if obj.customer_id and obj.customer else ""


class SegmentRuleSerializer(serializers.Serializer):
    """One rule. Which other fields apply depends on ``rule``."""

    rule = serializers.ChoiceField(choices=services.RULE_CHOICES)
    op = serializers.CharField(
        required=False, help_text="gte/lte (orders_count, total_spent); within/not_within."
    )
    value = serializers.CharField(required=False, help_text="Count or amount.")
    days = serializers.IntegerField(required=False)
    product_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    category_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    field = serializers.CharField(required=False, help_text="city or state (location).")
    values = serializers.ListField(child=serializers.CharField(), required=False)
    has = serializers.BooleanField(required=False, help_text="points: has points or none.")
    channel = serializers.ChoiceField(choices=Channel.choices, required=False)


class SegmentSerializer(serializers.ModelSerializer):
    rules = SegmentRuleSerializer(many=True)

    class Meta:
        model = Segment
        fields = ("id", "name", "rules", "created_at", "updated_at")


class SegmentWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    rules = SegmentRuleSerializer(many=True, required=False)


class SegmentPreviewRequestSerializer(serializers.Serializer):
    rules = SegmentRuleSerializer(many=True)


class AudienceMemberSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    first_name = serializers.CharField()
    last_name = serializers.CharField()


class SegmentPreviewSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    sample = AudienceMemberSerializer(many=True, help_text="The first 10, by email.")


class _Admin(TenantAdminAPIView):
    permission: ClassVar[str] = ""
    permissions_by_method: ClassVar[dict[str, str]] = {}

    def get_permissions(self):  # type: ignore[no-untyped-def]
        perm = self.permissions_by_method.get(self.request.method or "", self.permission)
        return [*super().get_permissions(), RequiresModule("campaigns")(), HasPermission(perm)()]


def _segment(pk: Any) -> Segment:
    try:
        return Segment.objects.get(pk=pk)
    except (Segment.DoesNotExist, ValueError, TypeError) as exc:
        raise ApiError("Segment not found.", "not_found", 404) from exc


def _rules_in(request: Request) -> Any:
    """Rules as sent (validated by the service, which reports errors per rule)."""
    return _body(request).get("rules")


class AudienceView(_Admin):
    permission = "campaigns.audience.view"

    @extend_schema(responses={200: AudienceCountsSerializer}, operation_id="audience_counts")
    def get(self, request: Request) -> Response:
        from apps.accounts.models import PrincipalType, User

        customers = User.objects.filter(
            principal_type=PrincipalType.CUSTOMER, status=User.Status.ACTIVE
        ).count()
        return Response(
            AudienceCountsSerializer(
                {
                    **services.counts(),
                    "customers": customers,
                    "whatsapp_offered": services.whatsapp_offered(),
                }
            ).data
        )


class ConsentHistoryView(_Admin):
    permission = "campaigns.audience.view"

    @extend_schema(
        parameters=[OpenApiParameter("q", str, required=False, description="Email or phone")],
        responses={200: ConsentEntrySerializer(many=True)},
        operation_id="audience_consents",
    )
    def get(self, request: Request) -> Response:
        rows = services.history(request.query_params.get("q", "")[:100])[:100]
        return Response(ConsentEntrySerializer(rows, many=True).data)


class OptInExportView(_Admin):
    permission = "campaigns.audience.export"

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.STR}, operation_id="audience_export")
    def get(self, request: Request) -> HttpResponse:
        from apps.audit import services as audit

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["email", "first_name", "last_name", "opted_in_at", "source"])
        n = 0
        for c in services.email_opt_ins().iterator(chunk_size=500):
            first = c.customer.first_name if c.customer_id and c.customer else ""
            last = c.customer.last_name if c.customer_id and c.customer else ""
            w.writerow(
                [safe_cell(v) for v in (c.address, first, last, c.created_at.isoformat(), c.source)]
            )
            n += 1
        audit.record("campaigns.opt_ins_exported", actor=request.user, changes={"rows": n})
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        stamp = timezone.localdate().isoformat()
        resp["Content-Disposition"] = f'attachment; filename="email-opt-ins-{stamp}.csv"'
        return resp


class SegmentsView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "campaigns.audience.view",
        "POST": "campaigns.segment.edit",
    }
    permission = "campaigns.audience.view"

    @extend_schema(responses={200: SegmentSerializer(many=True)}, operation_id="segments_list")
    def get(self, request: Request) -> Response:
        return Response(SegmentSerializer(Segment.objects.order_by("name")[:200], many=True).data)

    @extend_schema(request=SegmentWriteSerializer, responses={201: SegmentSerializer})
    def post(self, request: Request) -> Response:
        try:
            seg = services.save_segment(request.user, dict(_body(request)))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(SegmentSerializer(seg).data, status=201)


class SegmentDetailView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "campaigns.audience.view",
        "PATCH": "campaigns.segment.edit",
        "DELETE": "campaigns.segment.edit",
    }
    permission = "campaigns.audience.view"

    @extend_schema(responses={200: SegmentSerializer})
    def get(self, request: Request, segment_id: str) -> Response:
        return Response(SegmentSerializer(_segment(segment_id)).data)

    @extend_schema(request=SegmentWriteSerializer, responses={200: SegmentSerializer})
    def patch(self, request: Request, segment_id: str) -> Response:
        try:
            seg = services.save_segment(request.user, dict(_body(request)), _segment(segment_id))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(SegmentSerializer(seg).data)

    @extend_schema(responses={204: None})
    def delete(self, request: Request, segment_id: str) -> Response:
        services.delete_segment(request.user, _segment(segment_id))
        return Response(status=204)


class SegmentPreviewView(_Admin):
    """The live count for the rules being edited (nothing is saved)."""

    permission = "campaigns.audience.view"

    @extend_schema(
        request=SegmentPreviewRequestSerializer, responses={200: SegmentPreviewSerializer}
    )
    def post(self, request: Request) -> Response:
        try:
            data = services.preview(_rules_in(request))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(SegmentPreviewSerializer(data).data)


# --- storefront ------------------------------------------------------------------------------


class MarketingPreferencesSerializer(serializers.Serializer):
    available = serializers.BooleanField(help_text="The store sends offers (Campaigns is on).")
    email = serializers.BooleanField(help_text="Offers by email.")
    email_address = serializers.EmailField()
    whatsapp_offered = serializers.BooleanField()
    whatsapp = serializers.BooleanField(help_text="Offers on WhatsApp.")
    whatsapp_number = serializers.CharField()


class MarketingPreferencesWriteSerializer(serializers.Serializer):
    email = serializers.BooleanField(required=False)
    whatsapp = serializers.BooleanField(required=False)
    whatsapp_number = serializers.CharField(required=False, allow_blank=True, max_length=32)


class CustomerMarketingView(StoreAPIView):
    """The signed-in customer's choices about offers (separate from order updates)."""

    def _data(self, request: Request) -> dict[str, Any]:
        if not services.enabled():
            return {
                "available": False,
                "email": False,
                "email_address": request.user.email,
                "whatsapp_offered": False,
                "whatsapp": False,
                "whatsapp_number": "",
            }
        return {"available": True, **services.preferences(request.user)}

    @extend_schema(responses={200: MarketingPreferencesSerializer})
    def get(self, request: Request) -> Response:
        return Response(MarketingPreferencesSerializer(self._data(request)).data)

    @extend_schema(
        request=MarketingPreferencesWriteSerializer,
        responses={200: MarketingPreferencesSerializer},
    )
    def patch(self, request: Request) -> Response:
        try:
            services.update_preferences(request.user, dict(_body(request)), request._request)
        except services.CampaignError as exc:
            _raise(exc)
        return Response(MarketingPreferencesSerializer(self._data(request)).data)

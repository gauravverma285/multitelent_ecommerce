"""Marketing audience API: consent counts and history, segments, the opted-in export, and the
customer's own marketing preferences."""

from __future__ import annotations

import csv
import io
from typing import Any, ClassVar

from django.http import HttpResponse, HttpResponseRedirect
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import permissions as drf_permissions
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.analytics.services import safe_cell
from apps.campaigns import sending, services, whatsapp_sending
from apps.campaigns.models import Campaign, Channel, MarketingConsent, Segment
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
        try:
            services.delete_segment(request.user, _segment(segment_id))
        except services.CampaignError as exc:
            _raise(exc)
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


# --- email campaigns (step 7) ----------------------------------------------------------------


class CampaignBlockSerializer(serializers.Serializer):
    """One block. Which other fields apply depends on ``type``."""

    type = serializers.ChoiceField(
        choices=[(t, t) for t in ("heading", "text", "image", "button", "products", "coupon")]
    )
    text = serializers.CharField(required=False, help_text="heading, text, coupon")
    media_id = serializers.UUIDField(required=False, help_text="image")
    alt = serializers.CharField(required=False)
    link = serializers.CharField(required=False, help_text="image: optional link")
    label = serializers.CharField(required=False, help_text="button")
    url = serializers.CharField(required=False, help_text="button")
    product_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    code = serializers.CharField(required=False, help_text="coupon")


class CampaignFailureSerializer(serializers.Serializer):
    reason = serializers.CharField()
    count = serializers.IntegerField()


class CampaignReportSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    queued = serializers.IntegerField()
    sent = serializers.IntegerField()
    failed = serializers.IntegerField()
    skipped = serializers.IntegerField()
    opened = serializers.IntegerField(help_text="Approximate: some mail apps load images early.")
    clicked = serializers.IntegerField()
    unsubscribed = serializers.IntegerField()
    orders = serializers.IntegerField(help_text="Placed within 7 days of a click.")
    revenue = serializers.DecimalField(max_digits=14, decimal_places=2)
    delivered = serializers.IntegerField(help_text="WhatsApp: delivered or read.")
    read = serializers.IntegerField(help_text="WhatsApp: read (when the person shares receipts).")
    meta_limited = serializers.IntegerField(
        help_text="WhatsApp: not delivered because of Meta's limit on marketing messages."
    )
    failure_reasons = CampaignFailureSerializer(many=True)


class CampaignRowSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")
    segment_name = serializers.SerializerMethodField()
    sent = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Campaign
        fields = (
            "id",
            "name",
            "channel",
            "subject",
            "status",
            "status_label",
            "segment",
            "segment_name",
            "send_at",
            "started_at",
            "finished_at",
            "sent",
            "created_at",
        )

    def get_segment_name(self, obj: Campaign) -> str:
        return obj.segment.name if obj.segment_id and obj.segment else ""


class CampaignDetailSerializer(CampaignRowSerializer):
    blocks = CampaignBlockSerializer(many=True)
    report = serializers.SerializerMethodField()
    reachable = serializers.SerializerMethodField()

    class Meta(CampaignRowSerializer.Meta):
        fields = (
            *CampaignRowSerializer.Meta.fields,
            "preheader",
            "blocks",
            "template",
            "language",
            "params",
            "coupon_code",
            "last_error",
            "report",
            "reachable",
        )

    @extend_schema_field(CampaignReportSerializer)
    def get_report(self, obj: Campaign) -> dict[str, Any]:
        return CampaignReportSerializer(sending.report(obj)).data

    def get_reachable(self, obj: Campaign) -> int:
        """Customers who would get it if it were sent now."""
        return sending.customers_reachable(obj.segment, obj.channel)


class CampaignWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False)
    subject = serializers.CharField(max_length=150, required=False, allow_blank=True)
    preheader = serializers.CharField(max_length=150, required=False, allow_blank=True)
    segment = serializers.UUIDField(required=False, allow_null=True)
    blocks = CampaignBlockSerializer(many=True, required=False)
    channel = serializers.ChoiceField(
        choices=Channel.choices, required=False, help_text="Only when creating; email by default."
    )
    template = serializers.CharField(required=False, allow_blank=True)
    language = serializers.CharField(required=False, allow_blank=True)
    params = serializers.ListField(
        child=serializers.ChoiceField(choices=whatsapp_sending.PARAM_CHOICES),
        required=False,
    )
    coupon_code = serializers.CharField(required=False, allow_blank=True)


class WhatsAppParamSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()


class MarketingTemplateSerializer(serializers.Serializer):
    name = serializers.CharField()
    language = serializers.CharField()
    body = serializers.CharField()
    params = serializers.IntegerField(help_text="How many {{n}} placeholders the body has.")


class MarketingTemplatesSerializer(serializers.Serializer):
    templates = MarketingTemplateSerializer(many=True)
    param_choices = WhatsAppParamSerializer(many=True)


class CampaignPreviewRequestSerializer(serializers.Serializer):
    subject = serializers.CharField(required=False, allow_blank=True)
    preheader = serializers.CharField(required=False, allow_blank=True)
    blocks = CampaignBlockSerializer(many=True)


class CampaignPreviewSerializer(serializers.Serializer):
    html = serializers.CharField()
    text = serializers.CharField()


class CampaignScheduleSerializer(serializers.Serializer):
    send_at = serializers.DateTimeField(required=False, allow_null=True, help_text="Empty = now.")


class CampaignTestResultSerializer(serializers.Serializer):
    sent_to = serializers.EmailField()
    via = serializers.ChoiceField(
        choices=[("store", "store"), ("platform", "platform")],
        help_text="platform = the store has no email server yet (test sends only).",
    )


class CampaignSettingsSerializer(serializers.Serializer):
    hourly_limit = serializers.IntegerField()
    ready = serializers.BooleanField(help_text="Email campaigns can be sent now.")
    problems = serializers.ListField(child=serializers.CharField())
    whatsapp_hourly_limit = serializers.IntegerField()
    whatsapp_ready = serializers.BooleanField(help_text="WhatsApp campaigns can be sent now.")
    whatsapp_problems = serializers.ListField(child=serializers.CharField())


class CampaignSettingsWriteSerializer(serializers.Serializer):
    hourly_limit = serializers.IntegerField(required=False)
    whatsapp_hourly_limit = serializers.IntegerField(required=False)


def _campaign(pk: Any) -> Campaign:
    try:
        return Campaign.objects.select_related("segment").get(pk=pk)
    except (Campaign.DoesNotExist, ValueError, TypeError) as exc:
        raise ApiError("Campaign not found.", "not_found", 404) from exc


def _settings_data() -> dict[str, Any]:
    s = sending.get_settings()
    wa = sending.readiness(Channel.WHATSAPP)
    return {
        "hourly_limit": s.hourly_limit,
        **sending.readiness(),
        "whatsapp_hourly_limit": s.whatsapp_hourly_limit,
        "whatsapp_ready": wa["ready"],
        "whatsapp_problems": wa["problems"],
    }


class MarketingTemplatesView(_Admin):
    """ "Load approved templates": the WhatsApp account's MARKETING templates Meta approved."""

    permission = "campaigns.campaign.edit"

    @extend_schema(
        responses={200: MarketingTemplatesSerializer}, operation_id="campaign_whatsapp_templates"
    )
    def get(self, request: Request) -> Response:
        try:
            found = whatsapp_sending.marketing_templates()
        except services.CampaignError as exc:
            _raise(exc)
        data = {
            "templates": [
                {"name": t.name, "language": t.language, "body": t.body, "params": t.params}
                for t in found
            ],
            "param_choices": [{"code": k, "label": v} for k, v in whatsapp_sending.PARAMS.items()],
        }
        return Response(MarketingTemplatesSerializer(data).data)


class CampaignSettingsView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "campaigns.campaign.view",
        "PATCH": "campaigns.settings.manage_settings",
    }
    permission = "campaigns.campaign.view"

    @extend_schema(responses={200: CampaignSettingsSerializer}, operation_id="campaign_settings")
    def get(self, request: Request) -> Response:
        return Response(CampaignSettingsSerializer(_settings_data()).data)

    @extend_schema(
        request=CampaignSettingsWriteSerializer,
        responses={200: CampaignSettingsSerializer},
        operation_id="campaign_settings_update",
    )
    def patch(self, request: Request) -> Response:
        try:
            sending.update_settings(request.user, dict(_body(request)))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignSettingsSerializer(_settings_data()).data)


class CampaignsView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "campaigns.campaign.view",
        "POST": "campaigns.campaign.edit",
    }
    permission = "campaigns.campaign.view"

    @extend_schema(responses={200: CampaignRowSerializer(many=True)}, operation_id="campaigns_list")
    def get(self, request: Request) -> Response:
        from django.db.models import Count, Q

        rows = (
            Campaign.objects.select_related("segment")
            .annotate(sent=Count("recipients", filter=Q(recipients__status="sent")))
            .order_by("-created_at")[:200]
        )
        return Response(CampaignRowSerializer(rows, many=True).data)

    @extend_schema(request=CampaignWriteSerializer, responses={201: CampaignDetailSerializer})
    def post(self, request: Request) -> Response:
        try:
            c = sending.save_draft(request.user, dict(_body(request)))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignDetailSerializer(_campaign(c.pk)).data, status=201)


class CampaignDetailView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "campaigns.campaign.view",
        "PATCH": "campaigns.campaign.edit",
        "DELETE": "campaigns.campaign.edit",
    }
    permission = "campaigns.campaign.view"

    @extend_schema(responses={200: CampaignDetailSerializer})
    def get(self, request: Request, campaign_id: str) -> Response:
        return Response(CampaignDetailSerializer(_campaign(campaign_id)).data)

    @extend_schema(request=CampaignWriteSerializer, responses={200: CampaignDetailSerializer})
    def patch(self, request: Request, campaign_id: str) -> Response:
        try:
            c = sending.save_draft(request.user, dict(_body(request)), _campaign(campaign_id))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignDetailSerializer(_campaign(c.pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request: Request, campaign_id: str) -> Response:
        try:
            sending.delete_draft(request.user, _campaign(campaign_id))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(status=204)


class CampaignPreviewView(_Admin):
    """Render the editor's content exactly as it will be sent (nothing is saved)."""

    permission = "campaigns.campaign.view"

    @extend_schema(
        request=CampaignPreviewRequestSerializer, responses={200: CampaignPreviewSerializer}
    )
    def post(self, request: Request) -> Response:
        try:
            data = sending.preview(dict(_body(request)))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignPreviewSerializer(data).data)


class CampaignTestView(_Admin):
    """Send the saved campaign to the signed-in staff member (5 per 10 minutes)."""

    permission = "campaigns.campaign.edit"

    @extend_schema(request=None, responses={200: CampaignTestResultSerializer})
    def post(self, request: Request, campaign_id: str) -> Response:
        try:
            data = sending.send_test(request.user, _campaign(campaign_id))
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignTestResultSerializer(data).data)


class CampaignScheduleView(_Admin):
    permission = "campaigns.campaign.publish"

    @extend_schema(request=CampaignScheduleSerializer, responses={200: CampaignDetailSerializer})
    def post(self, request: Request, campaign_id: str) -> Response:
        data = CampaignScheduleSerializer(data=_body(request))
        data.is_valid(raise_exception=True)
        try:
            c = sending.schedule(
                request.user, _campaign(campaign_id), data.validated_data.get("send_at")
            )
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignDetailSerializer(_campaign(c.pk)).data)


class _CampaignAction(_Admin):
    permission = "campaigns.campaign.publish"
    action_name: ClassVar[str] = ""

    def post(self, request: Request, campaign_id: str) -> Response:
        try:
            c = sending.change_status(request.user, _campaign(campaign_id), self.action_name)
        except services.CampaignError as exc:
            _raise(exc)
        return Response(CampaignDetailSerializer(_campaign(c.pk)).data)


def _action_view(name: str) -> type[_CampaignAction]:
    # A new function per view: extend_schema stores its settings on the function itself.
    def post(self: _CampaignAction, request: Request, campaign_id: str) -> Response:
        return _CampaignAction.post(self, request, campaign_id)

    post = extend_schema(
        request=None, responses={200: CampaignDetailSerializer}, operation_id=f"campaigns_{name}"
    )(post)
    return type(
        f"Campaign{name.title()}View", (_CampaignAction,), {"action_name": name, "post": post}
    )


CampaignUnscheduleView = _action_view("unschedule")
CampaignPauseView = _action_view("pause")
CampaignResumeView = _action_view("resume")
CampaignCancelView = _action_view("cancel")


# --- storefront: tracking and one-click unsubscribe ------------------------------------------


class CampaignOpenView(StoreAPIView):
    """The 1x1 open pixel. Always answers with the image (an invalid token records nothing)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [drf_permissions.AllowAny]

    @extend_schema(
        parameters=[OpenApiParameter("t", str)], responses={(200, "image/gif"): OpenApiTypes.BINARY}
    )
    def get(self, request: Request) -> HttpResponse:
        sending.record_open(request.query_params.get("t", "")[:2000])
        resp = HttpResponse(sending.GIF, content_type="image/gif")
        resp["Cache-Control"] = "no-store, private"
        return resp


class CampaignClickView(StoreAPIView):
    """A tracked link: goes to the address fixed inside the signed token (never one taken from
    the query string), or to the store's home page when the token is not valid."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [drf_permissions.AllowAny]

    @extend_schema(parameters=[OpenApiParameter("t", str)], responses={302: None})
    def get(self, request: Request) -> HttpResponse:
        url = sending.record_click(request.query_params.get("t", "")[:4000])
        resp = HttpResponseRedirect(url or "/")
        resp["Cache-Control"] = "no-store, private"
        resp["Referrer-Policy"] = "no-referrer"
        return resp


class OneClickUnsubscribeView(StoreAPIView):
    """RFC 8058 one-click unsubscribe: mail apps POST ``List-Unsubscribe=One-Click`` here."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [drf_permissions.AllowAny]
    parser_classes: ClassVar[list] = []  # the body is form-encoded and not needed

    @extend_schema(parameters=[OpenApiParameter("token", str)], request=None, responses={200: None})
    def post(self, request: Request) -> HttpResponse:
        from apps.promotions.services import unsubscribe

        if not unsubscribe(request.query_params.get("token", "")[:2000], request._request):
            raise ApiError("This link is not valid.", "invalid_token", 400)
        return HttpResponse(status=200)

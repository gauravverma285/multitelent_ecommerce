"""Support tickets: tenant-admin API and platform API."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Prefetch, QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import CrossTenantMixin, PlatformViewSet, TenantAdminModelViewSet
from apps.audit import services as audit
from apps.support import services
from apps.support.models import Ticket, TicketMessage
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = TicketMessage
        fields = ["id", "author_name", "side", "body", "is_internal", "created_at"]
        read_only_fields = fields


class TicketSerializer(serializers.ModelSerializer):
    created_by_email = serializers.EmailField(source="created_by.email", read_only=True)

    class Meta:
        model = Ticket
        fields = [
            "id",
            "subject",
            "status",
            "priority",
            "category",
            "created_by_email",
            "last_message_at",
            "created_at",
        ]
        read_only_fields = fields


class TicketDetailSerializer(TicketSerializer):
    messages = serializers.SerializerMethodField()

    class Meta(TicketSerializer.Meta):
        fields = [*TicketSerializer.Meta.fields, "messages"]
        read_only_fields = fields

    @extend_schema_field(MessageSerializer(many=True))
    def get_messages(self, obj: Ticket) -> list[dict[str, Any]]:
        msgs = obj.messages.all()
        if not self.context.get("include_internal"):
            msgs = [m for m in msgs if not m.is_internal]
        return MessageSerializer(msgs, many=True).data  # type: ignore[return-value]


class PlatformTicketSerializer(TicketSerializer):
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)
    assigned_to_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta(TicketSerializer.Meta):
        fields = [*TicketSerializer.Meta.fields, "tenant_slug", "assigned_to_id"]
        read_only_fields = fields


class PlatformTicketDetailSerializer(TicketDetailSerializer):
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)
    assigned_to_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta(TicketDetailSerializer.Meta):
        fields = [*TicketDetailSerializer.Meta.fields, "tenant_slug", "assigned_to_id"]
        read_only_fields = fields


class TicketCreateSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=10000)
    category = serializers.ChoiceField(
        choices=Ticket.Category.choices, default=Ticket.Category.GENERAL
    )
    priority = serializers.ChoiceField(
        choices=Ticket.Priority.choices, default=Ticket.Priority.NORMAL
    )


class ReplySerializer(serializers.Serializer):
    body = serializers.CharField(max_length=10000)


class PlatformReplySerializer(ReplySerializer):
    is_internal = serializers.BooleanField(default=False)


class TicketUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Ticket.Status.choices, required=False)
    priority = serializers.ChoiceField(choices=Ticket.Priority.choices, required=False)
    assigned_to_id = serializers.UUIDField(required=False, allow_null=True)


def _filtered(qs: QuerySet[Ticket], request: Request) -> QuerySet[Ticket]:
    if st := request.query_params.get("status"):
        qs = qs.filter(status=st)
    return qs.order_by("-last_message_at")


_STATUS_PARAM = OpenApiParameter("status", str, enum=Ticket.Status.values)


# ---------------------------------------------------------------------------
# Tenant admin
# ---------------------------------------------------------------------------
class TenantTicketViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, TenantAdminModelViewSet
):
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "support.ticket.view",
        "retrieve": "support.ticket.view",
        "create": "support.ticket.create",
        "reply": "support.ticket.create",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = Ticket.objects.select_related("created_by").prefetch_related(
            Prefetch("messages", queryset=TicketMessage.objects.order_by("created_at"))
        )
        return _filtered(qs, self.request)

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return TicketDetailSerializer if self.action == "retrieve" else TicketSerializer

    @extend_schema(parameters=[_STATUS_PARAM])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=TicketCreateSerializer, responses={201: TicketDetailSerializer})
    def create(self, request: Request) -> Response:
        data = TicketCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ticket = services.open_ticket(user=request.user, **data.validated_data)
        return Response(TicketDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=ReplySerializer, responses={201: MessageSerializer})
    @action(detail=True, methods=["post"], url_path="messages")
    def reply(self, request: Request, pk: str | None = None) -> Response:
        ticket = self.get_object()
        data = ReplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            msg = services.add_message(
                ticket,
                user=request.user,
                body=data.validated_data["body"],
                side=TicketMessage.Side.TENANT,
            )
        except services.TicketClosed as exc:
            raise ApiError(str(exc), "ticket_closed", status.HTTP_409_CONFLICT) from exc
        return Response(MessageSerializer(msg).data, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------
class PlatformTicketViewSet(
    CrossTenantMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, PlatformViewSet
):
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "platform.support.view",
        "retrieve": "platform.support.view",
        "partial_update": "platform.support.edit",
        "reply": "platform.support.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = Ticket.objects.select_related("created_by", "tenant").prefetch_related(
            Prefetch("messages", queryset=TicketMessage.objects.order_by("created_at"))
        )
        if tenant := self.request.query_params.get("tenant"):
            qs = qs.filter(tenant__slug=tenant)
        return _filtered(qs, self.request)

    def get_serializer_class(self):  # type: ignore[no-untyped-def]
        return (
            PlatformTicketDetailSerializer
            if self.action == "retrieve"
            else PlatformTicketSerializer
        )

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "include_internal": True}

    @extend_schema(parameters=[_STATUS_PARAM, OpenApiParameter("tenant", str)])
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    @extend_schema(request=TicketUpdateSerializer, responses={200: PlatformTicketSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        ticket = self.get_object()
        data = TicketUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        for field, value in data.validated_data.items():
            setattr(ticket, field, value)
        ticket.save()
        audit.record(
            "platform.ticket_updated",
            actor=request.user,
            target=ticket,
            changes={k: str(v) for k, v in data.validated_data.items()},
        )
        return Response(PlatformTicketSerializer(ticket).data)

    @extend_schema(request=PlatformReplySerializer, responses={201: MessageSerializer})
    @action(detail=True, methods=["post"], url_path="messages")
    def reply(self, request: Request, pk: str | None = None) -> Response:
        ticket = self.get_object()
        data = PlatformReplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            msg = services.add_message(
                ticket,
                user=request.user,
                body=data.validated_data["body"],
                side=TicketMessage.Side.PLATFORM,
                is_internal=data.validated_data["is_internal"],
            )
        except services.TicketClosed as exc:
            raise ApiError(str(exc), "ticket_closed", status.HTTP_409_CONFLICT) from exc
        return Response(MessageSerializer(msg).data, status=status.HTTP_201_CREATED)

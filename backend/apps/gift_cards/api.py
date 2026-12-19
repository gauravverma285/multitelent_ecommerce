"""Gift cards API: store admin issuing and managing cards; the storefront balance check."""

from __future__ import annotations

from typing import Any, ClassVar

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import permissions, serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.accounts.api.base import StoreAPIView, TenantAdminAPIView
from apps.gift_cards import services
from apps.gift_cards.models import GiftCard, GiftCardEntry
from apps.modules.permissions import RequiresModule
from apps.orders.api import CheckoutResultSerializer
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError


def _raise(exc: services.GiftCardError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    return request.data if isinstance(request.data, dict) else {}


class GiftCardSettingsSerializer(serializers.Serializer):
    validity_months = serializers.IntegerField()
    sell_online = serializers.BooleanField()
    preset_amounts = serializers.ListField(
        child=serializers.DecimalField(max_digits=12, decimal_places=2)
    )
    allow_custom = serializers.BooleanField()
    custom_min = serializers.DecimalField(max_digits=12, decimal_places=2)
    custom_max = serializers.DecimalField(max_digits=12, decimal_places=2)


class GiftCardSettingsWriteSerializer(serializers.Serializer):
    validity_months = serializers.IntegerField(required=False)
    sell_online = serializers.BooleanField(required=False)
    preset_amounts = serializers.ListField(
        child=serializers.DecimalField(max_digits=12, decimal_places=2), required=False
    )
    allow_custom = serializers.BooleanField(required=False)
    custom_min = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)
    custom_max = serializers.DecimalField(max_digits=12, decimal_places=2, required=False)


class GiftCardRowSerializer(serializers.ModelSerializer):
    status_label = serializers.CharField(source="get_status_display")
    scheduled = serializers.SerializerMethodField()

    class Meta:
        model = GiftCard
        fields = (
            "id",
            "last4",
            "initial_value",
            "balance",
            "currency",
            "expires_on",
            "status",
            "status_label",
            "recipient_name",
            "recipient_email",
            "send_at",
            "sent_at",
            "scheduled",
            "created_at",
        )

    def get_scheduled(self, obj: GiftCard) -> bool:
        return bool(obj.send_at and not obj.sent_at)


class GiftCardEntrySerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display")
    order_number = serializers.SerializerMethodField()

    class Meta:
        model = GiftCardEntry
        fields = (
            "id",
            "kind",
            "kind_label",
            "amount",
            "balance_after",
            "order_number",
            "note",
            "created_at",
        )

    def get_order_number(self, obj: GiftCardEntry) -> str:
        return obj.order.number if obj.order_id and obj.order else ""


class GiftCardDetailSerializer(GiftCardRowSerializer):
    entries = serializers.SerializerMethodField()

    class Meta(GiftCardRowSerializer.Meta):
        fields = (
            *GiftCardRowSerializer.Meta.fields,
            "sender_name",
            "message",
            "note",
            "entries",
        )

    @extend_schema_field(GiftCardEntrySerializer(many=True))
    def get_entries(self, obj: GiftCard) -> list[dict[str, Any]]:
        return GiftCardEntrySerializer(obj.entries.select_related("order")[:200], many=True).data


class IssuedGiftCardSerializer(serializers.Serializer):
    card = GiftCardDetailSerializer()
    code = serializers.CharField(help_text="The full code. It is shown only this once.")


class GiftCardListSerializer(serializers.Serializer):
    active_count = serializers.IntegerField()
    outstanding = serializers.DecimalField(
        max_digits=14, decimal_places=2, help_text="Value left on active cards."
    )
    results = GiftCardRowSerializer(many=True)


class IssueGiftCardSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    recipient_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    recipient_email = serializers.EmailField(required=False, allow_blank=True)
    sender_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    message = serializers.CharField(required=False, allow_blank=True, max_length=500)
    send_at = serializers.DateTimeField(
        required=False, allow_null=True, help_text="Email it at this time; empty = now."
    )
    note = serializers.CharField(
        required=False, allow_blank=True, max_length=200, help_text="For staff only."
    )


class GiftCardStatusSerializer(serializers.Serializer):
    active = serializers.BooleanField()


class GiftCardAdjustSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="Positive to add, negative to remove."
    )
    note = serializers.CharField(max_length=200)


class _Admin(TenantAdminAPIView):
    permission: ClassVar[str] = ""
    permissions_by_method: ClassVar[dict[str, str]] = {}

    def get_permissions(self):  # type: ignore[no-untyped-def]
        perm = self.permissions_by_method.get(self.request.method or "", self.permission)
        return [*super().get_permissions(), RequiresModule("gift_cards")(), HasPermission(perm)()]


def _card(pk: Any) -> GiftCard:
    try:
        return GiftCard.objects.get(pk=pk)
    except (GiftCard.DoesNotExist, ValueError, TypeError) as exc:
        raise ApiError("Gift card not found.", "not_found", 404) from exc


class GiftCardSettingsView(_Admin):
    permission = "gift_cards.settings.manage_settings"

    @extend_schema(responses={200: GiftCardSettingsSerializer})
    def get(self, request: Request) -> Response:
        s = services.get_settings()
        return Response(GiftCardSettingsSerializer(services.public_settings(s)).data)

    @extend_schema(
        request=GiftCardSettingsWriteSerializer, responses={200: GiftCardSettingsSerializer}
    )
    def patch(self, request: Request) -> Response:
        try:
            s = services.update_settings(request.user, dict(_body(request)))
        except services.GiftCardError as exc:
            _raise(exc)
        return Response(GiftCardSettingsSerializer(services.public_settings(s)).data)


class GiftCardsView(_Admin):
    permissions_by_method: ClassVar[dict[str, str]] = {
        "GET": "gift_cards.card.view",
        "POST": "gift_cards.card.create",
    }
    permission = "gift_cards.card.view"

    @extend_schema(
        parameters=[
            OpenApiParameter("search", str, required=False, description="Code, last 4, recipient"),
            OpenApiParameter("status", str, required=False),
        ],
        responses={200: GiftCardListSerializer},
        operation_id="gift_cards_list",
    )
    def get(self, request: Request) -> Response:
        q = request.query_params
        rows = services.cards(q.get("search", "")[:100], q.get("status", ""))[:200]
        return Response(GiftCardListSerializer({**services.totals(), "results": rows}).data)

    @extend_schema(request=IssueGiftCardSerializer, responses={201: IssuedGiftCardSerializer})
    def post(self, request: Request) -> Response:
        try:
            card, code = services.issue(request.user, dict(_body(request)))
        except services.GiftCardError as exc:
            _raise(exc)
        card.refresh_from_db()
        return Response(
            IssuedGiftCardSerializer({"card": card, "code": services.display(code)}).data,
            status=201,
        )


class GiftCardDetailView(_Admin):
    permission = "gift_cards.card.view"

    @extend_schema(responses={200: GiftCardDetailSerializer})
    def get(self, request: Request, card_id: str) -> Response:
        return Response(GiftCardDetailSerializer(_card(card_id)).data)


class GiftCardStatusView(_Admin):
    permission = "gift_cards.card.edit"

    @extend_schema(request=GiftCardStatusSerializer, responses={200: GiftCardDetailSerializer})
    def post(self, request: Request, card_id: str) -> Response:
        active = _body(request).get("active")
        if not isinstance(active, bool):
            raise serializers.ValidationError({"active": ["Must be true or false."]})
        try:
            card = services.set_active(request.user, _card(card_id), active)
        except services.GiftCardError as exc:
            _raise(exc)
        return Response(GiftCardDetailSerializer(card).data)


class GiftCardAdjustView(_Admin):
    permission = "gift_cards.card.edit"

    @extend_schema(request=GiftCardAdjustSerializer, responses={200: GiftCardDetailSerializer})
    def post(self, request: Request, card_id: str) -> Response:
        body = _body(request)
        try:
            card = services.adjust(
                request.user, _card(card_id), body.get("amount"), body.get("note")
            )
        except services.GiftCardError as exc:
            _raise(exc)
        return Response(GiftCardDetailSerializer(card).data)


class GiftCardResendView(_Admin):
    permission = "gift_cards.card.create"

    @extend_schema(request=None, responses={202: None})
    def post(self, request: Request, card_id: str) -> Response:
        try:
            services.resend(request.user, _card(card_id))
        except services.GiftCardError as exc:
            _raise(exc)
        return Response(status=202)


# --- storefront ------------------------------------------------------------------------------


class GiftCardBalanceRequestSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=40)


class GiftCardBalanceSerializer(serializers.Serializer):
    last4 = serializers.CharField()
    balance = serializers.DecimalField(max_digits=12, decimal_places=2)
    currency = serializers.CharField()
    expires_on = serializers.DateField()
    status = serializers.ChoiceField(choices=GiftCard.Status.choices)
    problem = serializers.CharField(help_text="Why the card cannot be used now; empty if it can.")


class StoreGiftCardBalanceView(StoreAPIView):
    """Check a gift card's balance and expiry. Limited to 10 checks an hour per IP address."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_classes: ClassVar[list] = [ScopedRateThrottle]
    throttle_scope = "gift_card_check"

    @extend_schema(
        request=GiftCardBalanceRequestSerializer, responses={200: GiftCardBalanceSerializer}
    )
    def post(self, request: Request) -> Response:
        if not services.enabled():
            raise ApiError("This store does not sell gift cards.", "not_available", 404)
        b = services.check_balance(_body(request).get("code"), request.META.get("REMOTE_ADDR", ""))
        if b is None:
            raise ApiError("We couldn't find a gift card with that code.", "not_found", 404)
        return Response(
            GiftCardBalanceSerializer(
                {
                    "last4": b.last4,
                    "balance": b.balance,
                    "currency": b.currency,
                    "expires_on": b.expires_on,
                    "status": b.status,
                    "problem": b.problem,
                }
            ).data
        )


class StoreGiftCardShopSerializer(serializers.Serializer):
    available = serializers.BooleanField(help_text="The store sells gift cards online.")
    preset_amounts = serializers.ListField(
        child=serializers.DecimalField(max_digits=12, decimal_places=2)
    )
    allow_custom = serializers.BooleanField()
    custom_min = serializers.DecimalField(max_digits=12, decimal_places=2)
    custom_max = serializers.DecimalField(max_digits=12, decimal_places=2)
    validity_months = serializers.IntegerField()


class GiftCardPurchaseRequestSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    recipient_name = serializers.CharField(max_length=120)
    recipient_email = serializers.EmailField()
    sender_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    message = serializers.CharField(required=False, allow_blank=True, max_length=500)
    send_on = serializers.DateField(
        required=False, allow_null=True, help_text="Email it on this day (about 9 am)."
    )


class StoreGiftCardShopView(StoreAPIView):
    """What the storefront's gift card page offers."""

    permission_classes: ClassVar[list] = [permissions.AllowAny]

    @extend_schema(responses={200: StoreGiftCardShopSerializer})
    def get(self, request: Request) -> Response:
        from apps.gift_cards import sales

        s = services.get_settings() if services.enabled() else None
        data = services.public_settings(s) if s is not None else None
        return Response(
            StoreGiftCardShopSerializer(
                {
                    "available": sales.available(),
                    "preset_amounts": data["preset_amounts"] if data else [],
                    "allow_custom": bool(data and data["allow_custom"]),
                    "custom_min": data["custom_min"] if data else 0,
                    "custom_max": data["custom_max"] if data else 0,
                    "validity_months": data["validity_months"] if data else 12,
                }
            ).data
        )


class StoreGiftCardPurchaseView(StoreAPIView):
    """Buy a gift card (signed-in customers, online payment). Returns the order and the
    payment parameters, like checkout."""

    @extend_schema(
        request=GiftCardPurchaseRequestSerializer, responses={201: CheckoutResultSerializer}
    )
    def post(self, request: Request) -> Response:
        from apps.accounts.models import PrincipalType
        from apps.gift_cards import sales

        user = request.user
        if not (
            user
            and user.is_authenticated
            and getattr(user, "principal_type", None) == PrincipalType.CUSTOMER
        ):
            raise ApiError("Sign in to buy a gift card.", "sign_in_required", 403)
        try:
            order, params = sales.purchase(user, _body(request))
        except services.GiftCardError as exc:
            _raise(exc)
        return Response(
            CheckoutResultSerializer({"order": order, "payment": params}).data, status=201
        )

"""Marketplace API: seller (/api/v1/seller), store admin (/api/v1/admin/marketplace) and storefront.

Every endpoint is gated: while the marketplace is off it answers 404 as if it did not exist."""

from __future__ import annotations

from typing import Any, ClassVar

from django.db.models import Prefetch, Sum
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import mixins, parsers, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.api.base import (
    SellerAPIView,
    SellerViewSet,
    StoreAPIView,
    TenantAdminAPIView,
    TenantAdminModelViewSet,
)
from apps.catalog import services as catalog
from apps.catalog.api import (
    MatrixSerializer,
    ProductDetailSerializer,
    VariantWriteSerializer,
    visible_categories,
)
from apps.catalog.models import Product, ProductMedia, ProductVariant
from apps.inventory.models import StockLevel
from apps.marketplace import payouts, services
from apps.marketplace.models import (
    CommissionRule,
    LedgerEntry,
    Payout,
    Seller,
    SellerOrder,
    ShippingZone,
)
from apps.orders.courier_api import CourierBookSerializer as SellerCourierBook
from apps.orders.courier_api import CourierQuoteRequestSerializer as SellerCourierQuoteRequest
from apps.orders.courier_api import CourierQuoteSerializer as SellerCourierQuote
from apps.orders.documents import shipping_label_pdf
from apps.orders.models import Shipment
from apps.rbac.permissions import HasPermission
from core.api.exceptions import ApiError
from core.api.pagination import SmallPagePagination


def _raise(exc: services.MarketplaceError) -> None:
    if exc.fields and exc.status == 400:
        raise serializers.ValidationError({k: [v] for k, v in exc.fields.items()}) from exc
    raise ApiError(exc.detail, exc.code, exc.status) from exc


def _body(request: Request) -> dict[str, Any]:
    if not isinstance(request.data, dict):
        raise serializers.ValidationError({"non_field_errors": ["Expected an object."]})
    return dict(request.data)


def _gate() -> None:
    try:
        services.require_active()
    except services.MarketplaceError as exc:
        _raise(exc)


def _pdf(data: bytes, name: str) -> HttpResponse:
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------
class BalanceSerializer(serializers.Serializer):
    available = serializers.DecimalField(max_digits=12, decimal_places=2)
    held = serializers.DecimalField(max_digits=12, decimal_places=2)
    in_payout = serializers.DecimalField(
        max_digits=12, decimal_places=2, help_text="Proposed, approved or being paid."
    )
    paid_out = serializers.DecimalField(max_digits=12, decimal_places=2)
    lifetime_earnings = serializers.DecimalField(max_digits=12, decimal_places=2)


class RatingSerializer(serializers.Serializer):
    average = serializers.FloatField(allow_null=True)
    count = serializers.IntegerField()


class SellerSerializer(serializers.ModelSerializer):
    bank_account = serializers.SerializerMethodField()
    rating = serializers.SerializerMethodField()

    class Meta:
        model = Seller
        fields = [
            "id",
            "status",
            "slug",
            "business_name",
            "display_name",
            "description",
            "contact_name",
            "email",
            "phone",
            "gstin",
            "pan",
            "pickup_address",
            "bank_account_name",
            "bank_ifsc",
            "bank_account",
            "rejection_reason",
            "approved_at",
            "created_at",
            "rating",
        ]

    def get_bank_account(self, obj: Seller) -> str:
        return f"•••• {obj.bank_account_last4}"  # the full number is never returned

    @extend_schema_field(RatingSerializer)
    def get_rating(self, obj: Seller) -> dict[str, Any]:
        return services.seller_rating(obj)


class SellerAdminSerializer(SellerSerializer):
    balance = serializers.SerializerMethodField()

    class Meta(SellerSerializer.Meta):
        fields = [
            *SellerSerializer.Meta.fields,
            "balance",
            "courier_pickup_location",
            "courier_pickup_postcode",
        ]

    @extend_schema_field(BalanceSerializer)
    def get_balance(self, obj: Seller) -> dict[str, Any]:
        return BalanceSerializer(services.balance(obj)).data


class ApplicationSerializer(serializers.Serializer):
    business_name = serializers.CharField(allow_blank=True)
    display_name = serializers.CharField(allow_blank=True)
    contact_name = serializers.CharField(allow_blank=True)
    email = serializers.CharField(allow_blank=True)
    phone = serializers.CharField(allow_blank=True)
    gstin = serializers.CharField(required=False, allow_blank=True)
    pan = serializers.CharField(allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)
    pickup_address = serializers.DictField()
    bank_account_name = serializers.CharField(allow_blank=True)
    bank_ifsc = serializers.CharField(allow_blank=True)
    bank_account_number = serializers.CharField(allow_blank=True, write_only=True)


class ApplicationResultSerializer(serializers.Serializer):
    status = serializers.CharField()
    message = serializers.CharField()


class LineSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    product_name = serializers.CharField()
    variant_label = serializers.CharField()
    sku = serializers.CharField()
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2)
    commission_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    commission_rule = serializers.CharField()
    shipped_quantity = serializers.IntegerField()


class SellerTrackingEventSerializer(serializers.Serializer):
    at = serializers.DateTimeField(allow_null=True)
    location = serializers.CharField()
    text = serializers.CharField()


class SellerTrackingSerializer(serializers.Serializer):
    carrier = serializers.CharField()
    number = serializers.CharField()
    url = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    is_courier = serializers.BooleanField()
    pickup_scheduled_for = serializers.DateTimeField(allow_null=True)
    cod_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    events = SellerTrackingEventSerializer(many=True)


class SellerCourierOptionSerializer(serializers.Serializer):
    account = serializers.CharField(help_text='Account id, or "store" for the store\'s account.')
    label = serializers.CharField()
    provider = serializers.CharField()
    ready = serializers.BooleanField()
    note = serializers.CharField()


class SellerCourierLabelSerializer(serializers.Serializer):
    url = serializers.CharField()


class CourierPickupWriteSerializer(serializers.Serializer):
    courier_pickup_location = serializers.CharField(required=False, allow_blank=True)
    courier_pickup_postcode = serializers.CharField(required=False, allow_blank=True)


class SellerOrderSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.number")
    seller_name = serializers.CharField(source="seller.display_name")
    payment_method = serializers.CharField(source="order.payment_method")
    lines = serializers.SerializerMethodField()
    shipping_address = serializers.SerializerMethodField()
    tracking = serializers.SerializerMethodField()

    class Meta:
        model = SellerOrder
        fields = [
            "id",
            "number",
            "order_number",
            "seller_name",
            "status",
            "subtotal",
            "commission_total",
            "earning_total",
            "payment_method",
            "created_at",
            "accepted_at",
            "dispatched_at",
            "delivered_at",
            "reject_reason",
            "lines",
            "shipping_address",
            "tracking",
        ]

    def get_lines(self, obj: SellerOrder) -> list[dict[str, Any]]:
        return LineSerializer(
            [ln for ln in obj.order.lines.all() if ln.seller_id == obj.seller_id], many=True
        ).data

    def get_shipping_address(self, obj: SellerOrder) -> dict[str, Any]:
        # Only what is needed to ship (no email / customer account details).
        a = obj.order.shipping_address or {}
        keys = (
            "full_name",
            "phone",
            "line1",
            "line2",
            "landmark",
            "city",
            "state",
            "postal_code",
            "country",
        )
        return (
            {k: a.get(k, "") for k in keys}
            if obj.status not in ("awaiting_payment", "pending")
            else {
                "city": a.get("city", ""),
                "state": a.get("state", ""),
                "postal_code": a.get("postal_code", ""),
            }
        )

    @extend_schema_field(SellerTrackingSerializer(allow_null=True))
    def get_tracking(self, obj: SellerOrder) -> dict[str, Any] | None:
        s = obj.shipment
        if s is None:
            return None
        scans = sorted(
            (e for e in s.tracking.all() if e.source != "staff"),
            key=lambda e: e.at or e.created_at,
            reverse=True,
        )
        return {
            "carrier": s.carrier,
            "number": s.tracking_number,
            "url": s.tracking_url,
            "status": s.status,
            "status_label": s.get_status_display(),
            "is_courier": s.courier_account_id is not None,
            "pickup_scheduled_for": s.pickup_scheduled_for,
            "cod_amount": str(s.cod_amount),
            "events": [{"at": e.at, "location": e.location, "text": e.text} for e in scans[:30]],
        }


class LedgerSerializer(serializers.ModelSerializer):
    class Meta:
        model = LedgerEntry
        fields = ["id", "kind", "amount", "available_at", "reference", "note", "created_at"]


class PayoutSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.display_name")
    destination = serializers.SerializerMethodField(
        help_text="Where the seller's payouts go now (masked)."
    )
    details_changed = serializers.SerializerMethodField(
        help_text="The seller changed their payout details after this payout was proposed."
    )

    class Meta:
        model = Payout
        fields = [
            "id",
            "seller",
            "seller_name",
            "amount",
            "reference",
            "note",
            "method",
            "status",
            "mode",
            "destination",
            "details_changed",
            "provider_payout_id",
            "failure_reason",
            "attempts",
            "approved_at",
            "processed_at",
            "created_at",
        ]

    def get_destination(self, obj: Payout) -> str:
        return payouts.destination(obj.seller)

    def get_details_changed(self, obj: Payout) -> bool:
        changed = obj.seller.payout_details_changed_at
        return bool(changed and obj.method == Payout.Method.RAZORPAYX and changed > obj.created_at)


class PayoutIdsSerializer(serializers.Serializer):
    ids = serializers.ListField(child=serializers.UUIDField(), max_length=500)


class PayoutAccountChoiceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    label = serializers.CharField()
    status = serializers.CharField()


class PayoutSettingsSerializer(serializers.Serializer):
    account = serializers.UUIDField(allow_null=True)
    account_ready = serializers.BooleanField()
    minimum = serializers.DecimalField(max_digits=12, decimal_places=2)
    mode = serializers.CharField()
    mode_choices = serializers.ListField(child=serializers.CharField())
    accounts = PayoutAccountChoiceSerializer(many=True)
    webhook_path = serializers.CharField()


class PayoutSettingsWriteSerializer(serializers.Serializer):
    account = serializers.UUIDField(required=False, allow_null=True)
    minimum = serializers.CharField(required=False)
    mode = serializers.CharField(required=False)


class PayoutDetailsSerializer(serializers.Serializer):
    method = serializers.CharField()
    bank_account_name = serializers.CharField()
    bank_ifsc = serializers.CharField()
    bank_account = serializers.CharField()
    upi_id = serializers.CharField(help_text="Masked.")
    destination = serializers.CharField()
    changed_at = serializers.DateTimeField(allow_null=True)
    locked = serializers.BooleanField(help_text="A payout is approved or being paid.")


class PayoutDetailsWriteSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=["bank", "upi"])
    bank_account_name = serializers.CharField(required=False, allow_blank=True)
    bank_ifsc = serializers.CharField(required=False, allow_blank=True)
    bank_account_number = serializers.CharField(required=False, allow_blank=True, write_only=True)
    upi_id = serializers.CharField(required=False, allow_blank=True)


class RazorpayXResultSerializer(serializers.Serializer):
    result = serializers.CharField()


class PayoutWriteSerializer(serializers.Serializer):
    seller = serializers.UUIDField()
    amount = serializers.CharField()
    reference = serializers.CharField(allow_blank=True)
    note = serializers.CharField(required=False, allow_blank=True)


class DispatchSerializer(serializers.Serializer):
    carrier = serializers.CharField(required=False, allow_blank=True)
    tracking_number = serializers.CharField(required=False, allow_blank=True)
    tracking_url = serializers.CharField(required=False, allow_blank=True)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True)


class AnalyticsDaySerializer(serializers.Serializer):
    day = serializers.DateField()
    orders = serializers.IntegerField()
    sales = serializers.DecimalField(max_digits=12, decimal_places=2)
    earnings = serializers.DecimalField(max_digits=12, decimal_places=2)


class TopProductSerializer(serializers.Serializer):
    name = serializers.CharField()
    units = serializers.IntegerField()
    sales = serializers.DecimalField(max_digits=12, decimal_places=2)


class DashboardSerializer(serializers.Serializer):
    days = serializers.IntegerField()
    orders = serializers.IntegerField()
    sales = serializers.DecimalField(max_digits=12, decimal_places=2)
    earnings = serializers.DecimalField(max_digits=12, decimal_places=2)
    pending = serializers.IntegerField()
    daily = AnalyticsDaySerializer(many=True)
    top_products = TopProductSerializer(many=True)
    balance = BalanceSerializer()


class StockRowSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    product = serializers.CharField()
    sku = serializers.CharField()
    on_hand = serializers.IntegerField()
    reserved = serializers.IntegerField()


class StockAdjustSerializer(serializers.Serializer):
    variant = serializers.UUIDField()
    quantity_change = serializers.IntegerField()
    reason = serializers.CharField()
    note = serializers.CharField(required=False, allow_blank=True)


class SellerProductSerializer(ProductDetailSerializer):
    approval_status = serializers.CharField()
    rejection_reason = serializers.CharField()

    class Meta(ProductDetailSerializer.Meta):
        fields = [*ProductDetailSerializer.Meta.fields, "approval_status", "rejection_reason"]


class UploadSerializer(serializers.Serializer):
    file = serializers.FileField()


class MediaOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    url = serializers.CharField()


class CategoryOptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    depth = serializers.IntegerField()


# ---------------------------------------------------------------------------
# Seller endpoints (/api/v1/seller)
# ---------------------------------------------------------------------------
class _Seller(SellerAPIView):
    def seller(self, request: Request) -> Seller:
        try:
            return services.seller_for_user(request.user)
        except services.MarketplaceError as exc:
            _raise(exc)
        raise AssertionError  # unreachable


class SellerProfileView(_Seller):
    @extend_schema(responses={200: SellerSerializer})
    def get(self, request: Request) -> Response:
        return Response(SellerSerializer(self.seller(request)).data)


class SellerDashboardView(_Seller):
    @extend_schema(
        parameters=[OpenApiParameter("days", OpenApiTypes.INT)],
        responses={200: DashboardSerializer},
    )
    def get(self, request: Request) -> Response:
        seller = self.seller(request)
        days = min(max(int(request.query_params.get("days") or 30), 1), 365)
        return Response(
            DashboardSerializer(
                {**services.analytics(seller, days), "balance": services.balance(seller)}
            ).data
        )


class SellerCategoriesView(_Seller):
    @extend_schema(responses={200: CategoryOptionSerializer(many=True)})
    def get(self, request: Request) -> Response:
        self.seller(request)
        return Response(CategoryOptionSerializer(visible_categories(), many=True).data)


class SellerAttributeOptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class SellerCategoryAttributeSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField()
    is_variant = serializers.BooleanField()
    is_required = serializers.BooleanField()
    options = SellerAttributeOptionSerializer(many=True)


def _variant_attributes(category_ids: list[str]) -> list[Any]:
    return [a for a in catalog.applicable_attributes(category_ids) if a.is_variant]


class SellerCategoryAttributesView(_Seller):
    """What a product in this category can vary by (Size, Colour...) and must describe."""

    @extend_schema(
        parameters=[OpenApiParameter("category", OpenApiTypes.UUID, required=True)],
        responses={200: SellerCategoryAttributeSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        self.seller(request)
        raw = request.query_params.get("category") or ""
        if raw not in {str(c.pk) for c in visible_categories()}:
            raise ApiError("Choose a category.", "invalid", 400)
        out = [
            {
                "code": a.code,
                "name": a.name,
                "type": a.type,
                "is_variant": a.is_variant,
                "is_required": a.is_required,
                "options": [{"value": o.value, "label": o.label} for o in a._opts],
            }
            for a in catalog.applicable_attributes([raw])
            if a.is_variant or a.is_required
        ]
        return Response(SellerCategoryAttributeSerializer(out, many=True).data)


class SellerMediaView(_Seller):
    parser_classes: ClassVar[list] = [parsers.MultiPartParser]

    @extend_schema(
        request={"multipart/form-data": UploadSerializer}, responses={201: MediaOutSerializer}
    )
    def post(self, request: Request) -> Response:
        seller = self.seller(request)
        data = UploadSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        from apps.builder import services as builder

        try:
            asset = builder.upload_image(seller.user, data.validated_data["file"])
        except builder.BuilderError as exc:
            raise ApiError(exc.detail, exc.code, exc.status) from exc
        return Response({"id": asset.pk, "url": asset.file.url}, status=201)


class SellerProductViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, SellerViewSet):
    serializer_class = SellerProductSerializer
    pagination_class = SmallPagePagination

    def get_queryset(self):  # type: ignore[no-untyped-def]
        if getattr(self, "swagger_fake_view", False):
            return Product.objects.none()
        seller = services.seller_for_user(self.request.user)
        return (
            Product.objects.filter(seller=seller)
            .prefetch_related(
                Prefetch("variants", queryset=ProductVariant.objects.prefetch_related("media")),
                Prefetch("media", queryset=ProductMedia.objects.select_related("asset")),
                "category_links",
                "bundle_items__variant__product",
                "customization_fields",
                "files",
            )
            .order_by("-updated_at")
        )

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        try:
            services.seller_for_user(request.user)
        except services.MarketplaceError as exc:
            _raise(exc)

    def _out(self, product: Product, code: int = 200) -> Response:
        return Response(
            SellerProductSerializer(self.get_queryset().get(pk=product.pk)).data, status=code
        )

    @extend_schema(request=OpenApiTypes.OBJECT, responses={201: SellerProductSerializer})
    def create(self, request: Request) -> Response:
        try:
            p = services.save_seller_product(
                services.seller_for_user(request.user), None, _body(request)
            )
        except services.MarketplaceError as exc:
            _raise(exc)
        return self._out(p, 201)

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: SellerProductSerializer})
    def update(self, request: Request, pk: str | None = None) -> Response:
        try:
            p = services.save_seller_product(
                services.seller_for_user(request.user), self.get_object(), _body(request)
            )
        except services.MarketplaceError as exc:
            _raise(exc)
        return self._out(p)

    @extend_schema(request=MatrixSerializer, responses={200: VariantWriteSerializer(many=True)})
    @action(detail=False, methods=["post"], url_path="variant-matrix", pagination_class=None)
    def variant_matrix(self, request: Request) -> Response:
        """Variant rows for every combination of the chosen options (same rules as the admin).
        Nothing is saved."""
        data = MatrixSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        attrs = _variant_attributes([str(c) for c in v.get("categories", [])])
        specs = {a.code: catalog.spec_of(a, a._opts) for a in attrs}
        try:
            rows = catalog.variant_matrix(
                v.get("name", ""),
                v.get("base_sku", ""),
                v["options"],
                specs,
                v.get("price") or None,
            )
        except catalog.CatalogError as exc:
            if exc.fields and exc.status == 400:
                raise serializers.ValidationError({k: [m] for k, m in exc.fields.items()}) from exc
            raise ApiError(exc.detail, exc.code, exc.status) from exc
        return Response(rows)


class SellerStockView(_Seller):
    @extend_schema(responses={200: StockRowSerializer(many=True)})
    def get(self, request: Request) -> Response:
        seller = self.seller(request)
        rows = []
        for v in ProductVariant.objects.filter(
            product__seller=seller, track_inventory=True
        ).select_related("product"):
            agg = StockLevel.objects.filter(variant=v, location=seller.location).aggregate(
                o=Sum("on_hand"), r=Sum("reserved")
            )
            rows.append(
                {
                    "variant": v.pk,
                    "product": v.product.name,
                    "sku": v.sku,
                    "on_hand": agg["o"] or 0,
                    "reserved": agg["r"] or 0,
                }
            )
        return Response(StockRowSerializer(rows, many=True).data)

    @extend_schema(request=StockAdjustSerializer, responses={201: StockRowSerializer(many=True)})
    def post(self, request: Request) -> Response:
        seller = self.seller(request)
        StockAdjustSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            services.seller_adjust_stock(
                seller, {**_body(request), "variant": str(request.data.get("variant"))}
            )
        except services.MarketplaceError as exc:
            _raise(exc)
        resp = self.get(request)
        resp.status_code = 201
        return resp


class SellerOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, SellerViewSet):
    serializer_class = SellerOrderSerializer
    pagination_class = SmallPagePagination

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        try:
            self.me = services.seller_for_user(request.user)
        except services.MarketplaceError as exc:
            _raise(exc)

    def get_queryset(self):  # type: ignore[no-untyped-def]
        if getattr(self, "swagger_fake_view", False):
            return SellerOrder.objects.none()
        qs = SellerOrder.objects.filter(seller=self.me).exclude(
            status=SellerOrder.Status.AWAITING_PAYMENT
        )
        st = self.request.query_params.get("status")
        qs = qs.filter(status=st) if st in SellerOrder.Status.values else qs
        return qs.select_related("order", "seller", "shipment").prefetch_related(
            "order__lines", "shipment__tracking"
        )

    def _do(self, fn: Any, *args: Any) -> Response:
        try:
            so = fn(self.me, self.get_object(), *args)
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(SellerOrderSerializer(self.get_queryset().get(pk=so.pk)).data)

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR)],
        responses={200: SellerOrderSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    @extend_schema(request=None, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"])
    def accept(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.accept)

    @extend_schema(request=ReasonSerializer, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        return self._do(
            services.reject, str(request.data.get("reason") or "Unable to fulfil")[:300]
        )

    @extend_schema(request=None, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"])
    def pack(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.pack)

    @extend_schema(request=DispatchSerializer, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_order(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.dispatch, _body(request))

    @extend_schema(responses={200: SellerCourierOptionSerializer(many=True)})
    @action(detail=False, methods=["get"], url_path="courier-options")
    def courier_options(self, request: Request) -> Response:
        """Courier accounts the seller can book with (their own, or the store's if shared)."""
        return Response(
            SellerCourierOptionSerializer(services.courier_options(self.me), many=True).data
        )

    @extend_schema(request=SellerCourierQuoteRequest, responses={200: SellerCourierQuote})
    @action(detail=True, methods=["post"], url_path="courier-rates")
    def courier_rates(self, request: Request, pk: str | None = None) -> Response:
        try:
            quote = services.courier_rates(self.me, self.get_object(), _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(SellerCourierQuote(quote).data)

    @extend_schema(request=SellerCourierBook, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"], url_path="courier")
    def courier(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.book_courier, _body(request))

    @extend_schema(request=None, responses={200: SellerOrderSerializer})
    @action(detail=True, methods=["post"], url_path="courier-cancel")
    def courier_cancel(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.cancel_courier)

    @extend_schema(request=None, responses={200: SellerCourierLabelSerializer})
    @action(detail=True, methods=["post"], url_path="courier-label")
    def courier_label(self, request: Request, pk: str | None = None) -> Response:
        try:
            url = services.courier_label(self.me, self.get_object())
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response({"url": url})

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def label(self, request: Request, pk: str | None = None) -> HttpResponse:
        so = self.get_object()
        if so.shipment is None:
            raise ApiError("Dispatch the order to get its label.", "not_dispatched", 409)
        return _pdf(
            shipping_label_pdf(so.shipment, request.user.tenant.name, so.seller.pickup_address),
            f"label-{so.shipment.number}.pdf",
        )


class EarningsSerializer(serializers.Serializer):
    balance = BalanceSerializer()
    entries = LedgerSerializer(many=True)


class SellerEarningsView(_Seller):
    @extend_schema(responses={200: EarningsSerializer})
    def get(self, request: Request) -> Response:
        seller = self.seller(request)
        entries = LedgerEntry.objects.filter(seller=seller).order_by("-created_at")[:200]
        return Response(
            EarningsSerializer({"balance": services.balance(seller), "entries": entries}).data
        )


class SellerPayoutDetailsView(_Seller):
    """Where the seller's automatic payouts go: their bank account or a UPI id."""

    @extend_schema(responses={200: PayoutDetailsSerializer})
    def get(self, request: Request) -> Response:
        return Response(PayoutDetailsSerializer(payouts.payout_details(self.seller(request))).data)

    @extend_schema(request=PayoutDetailsWriteSerializer, responses={200: PayoutDetailsSerializer})
    def put(self, request: Request) -> Response:
        seller = self.seller(request)
        PayoutDetailsWriteSerializer(data=_body(request)).is_valid(raise_exception=True)
        try:
            data = payouts.update_payout_details(seller, _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutDetailsSerializer(data).data)


class SellerPayoutsView(_Seller):
    @extend_schema(responses={200: PayoutSerializer(many=True)})
    def get(self, request: Request) -> Response:
        seller = self.seller(request)
        return Response(
            PayoutSerializer(
                Payout.objects.filter(seller=seller).select_related("seller"), many=True
            ).data
        )


# ---------------------------------------------------------------------------
# Store admin (/api/v1/admin/marketplace)
# ---------------------------------------------------------------------------
class SettingsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    module_enabled = serializers.BooleanField()
    require_product_approval = serializers.BooleanField()
    default_commission_type = serializers.CharField()
    default_commission_value = serializers.DecimalField(max_digits=10, decimal_places=2)


class SettingsWriteSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    require_product_approval = serializers.BooleanField(required=False)
    default_commission_type = serializers.CharField(required=False)
    default_commission_value = serializers.CharField(required=False)


class PayoutSettingsView(TenantAdminAPIView):
    """Automatic payouts: the RazorpayX account to pay from, the minimum and the bank mode."""

    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("marketplace.settings.manage_settings")()]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        _gate()

    @extend_schema(responses={200: PayoutSettingsSerializer})
    def get(self, request: Request) -> Response:
        return Response(PayoutSettingsSerializer(payouts.public_settings()).data)

    @extend_schema(request=PayoutSettingsWriteSerializer, responses={200: PayoutSettingsSerializer})
    def patch(self, request: Request) -> Response:
        PayoutSettingsWriteSerializer(data=_body(request)).is_valid(raise_exception=True)
        try:
            data = payouts.update_settings(request.user, _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSettingsSerializer(data).data)


class RazorpayXWebhookView(StoreAPIView):
    """RazorpayX → us: ``payout.*`` events signed with the store's webhook secret
    (``X-Razorpay-Signature``)."""

    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]
    throttle_scope = "razorpayx_webhook"

    def get_throttles(self):  # type: ignore[no-untyped-def]
        from rest_framework.throttling import ScopedRateThrottle

        return [ScopedRateThrottle()]

    @extend_schema(request=None, responses={200: RazorpayXResultSerializer})
    def post(self, request: Request) -> Response:
        raw = request._request.body
        if len(raw) > 512 * 1024:
            raise ApiError("Update too large.", "too_large", 413)
        try:
            result = payouts.receive(raw, request.headers.get("X-Razorpay-Signature", ""))
        except payouts.WebhookError as exc:
            # Answered without raising, so a rejected call stays in the account's log.
            return Response(
                {
                    "type": f"urn:problem:{exc.code}",
                    "code": exc.code,
                    "detail": exc.detail,
                    "fields": {},
                },
                status=exc.status,
            )
        return Response(RazorpayXResultSerializer({"result": result}).data)


class MarketplaceSettingsView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("marketplace.settings.manage_settings")()]

    def _out(self) -> Response:
        s = services.settings_for_tenant()
        return Response(
            SettingsSerializer(
                {
                    "enabled": s.enabled,
                    "module_enabled": services.module_enabled(),
                    "require_product_approval": s.require_product_approval,
                    "default_commission_type": s.default_commission_type,
                    "default_commission_value": s.default_commission_value,
                }
            ).data
        )

    @extend_schema(responses={200: SettingsSerializer})
    def get(self, request: Request) -> Response:
        return self._out()

    @extend_schema(request=SettingsWriteSerializer, responses={200: SettingsSerializer})
    def patch(self, request: Request) -> Response:
        try:
            services.update_settings(request.user, _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return self._out()


class _Gated(TenantAdminModelViewSet):
    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        _gate()


class AdminSellerViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, _Gated):
    serializer_class = SellerAdminSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "marketplace.seller.view",
        "retrieve": "marketplace.seller.view",
        "approve": "marketplace.seller.approve",
        "reject": "marketplace.seller.approve",
        "suspend": "marketplace.seller.edit",
        "reactivate": "marketplace.seller.edit",
        "courier_pickup": "marketplace.seller.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        st = self.request.query_params.get("status")
        qs = Seller.objects.all()
        return qs.filter(status=st) if st in Seller.Status.values else qs

    @extend_schema(
        parameters=[OpenApiParameter("status", OpenApiTypes.STR)],
        responses={200: SellerAdminSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    def _do(self, fn: Any, *args: Any) -> Response:
        try:
            seller = fn(self.request.user, self.get_object(), *args)
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(SellerAdminSerializer(seller).data)

    @extend_schema(request=None, responses={200: SellerAdminSerializer})
    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.approve_seller)

    @extend_schema(request=ReasonSerializer, responses={200: SellerAdminSerializer})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        return self._do(
            services.set_seller_status,
            Seller.Status.REJECTED,
            str(request.data.get("reason") or ""),
        )

    @extend_schema(request=ReasonSerializer, responses={200: SellerAdminSerializer})
    @action(detail=True, methods=["post"])
    def suspend(self, request: Request, pk: str | None = None) -> Response:
        return self._do(
            services.set_seller_status,
            Seller.Status.SUSPENDED,
            str(request.data.get("reason") or ""),
        )

    @extend_schema(request=None, responses={200: SellerAdminSerializer})
    @action(detail=True, methods=["post"])
    def reactivate(self, request: Request, pk: str | None = None) -> Response:
        return self._do(services.set_seller_status, Seller.Status.APPROVED)

    @extend_schema(request=CourierPickupWriteSerializer, responses={200: SellerAdminSerializer})
    @action(detail=True, methods=["post"], url_path="courier-pickup")
    def courier_pickup(self, request: Request, pk: str | None = None) -> Response:
        """Phase 13: the seller's pickup location in the store's courier account."""
        return self._do(services.set_courier_pickup, _body(request))


class PendingProductSerializer(serializers.ModelSerializer):
    seller_name = serializers.CharField(source="seller.display_name")
    price = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "status",
            "approval_status",
            "rejection_reason",
            "seller_name",
            "price",
            "updated_at",
        ]

    def get_price(self, obj: Product) -> str | None:
        return str(obj.price_min) if obj.price_min is not None else None


class AdminProductApprovalViewSet(mixins.ListModelMixin, _Gated):
    serializer_class = PendingProductSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "marketplace.product.approve",
        "approve": "marketplace.product.approve",
        "reject": "marketplace.product.approve",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        st = self.request.query_params.get("approval_status") or "pending"
        return Product.objects.filter(seller__isnull=False, approval_status=st).select_related(
            "seller"
        )

    @extend_schema(
        parameters=[OpenApiParameter("approval_status", OpenApiTypes.STR)],
        responses={200: PendingProductSerializer(many=True)},
    )
    def list(self, request: Request) -> Response:
        return super().list(request)

    @extend_schema(request=None, responses={200: PendingProductSerializer})
    @action(detail=True, methods=["post"])
    def approve(self, request: Request, pk: str | None = None) -> Response:
        try:
            p = services.review_product(request.user, self.get_object(), True)
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PendingProductSerializer(p).data)

    @extend_schema(request=ReasonSerializer, responses={200: PendingProductSerializer})
    @action(detail=True, methods=["post"])
    def reject(self, request: Request, pk: str | None = None) -> Response:
        try:
            p = services.review_product(
                request.user, self.get_object(), False, str(request.data.get("reason") or "")
            )
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PendingProductSerializer(p).data)


class CommissionRuleSerializer(serializers.ModelSerializer):
    target_name = serializers.SerializerMethodField()

    class Meta:
        model = CommissionRule
        fields = [
            "id",
            "scope",
            "product",
            "seller",
            "category",
            "commission_type",
            "value",
            "target_name",
        ]

    def get_target_name(self, obj: CommissionRule) -> str:
        target = obj.product or obj.seller or obj.category
        return str(getattr(target, "name", None) or getattr(target, "display_name", ""))

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        scope = attrs.get("scope")
        if scope not in CommissionRule.Scope.values:
            raise serializers.ValidationError({"scope": ["Choose product, seller or category."]})
        for field in ("product", "seller", "category"):
            if field != scope:
                attrs[field] = None
            elif attrs.get(field) is None:
                raise serializers.ValidationError({field: ["Choose one."]})
        if attrs.get("commission_type") == "percentage" and attrs.get("value", 0) > 100:
            raise serializers.ValidationError({"value": ["At most 100%."]})
        return attrs


class AdminCommissionRuleViewSet(
    mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, _Gated
):
    serializer_class = CommissionRuleSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "marketplace.commission.view",
        "create": "marketplace.commission.edit",
        "destroy": "marketplace.commission.edit",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return CommissionRule.objects.select_related("product", "seller", "category")

    def perform_create(self, serializer: Any) -> None:
        from django.db import IntegrityError, transaction

        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError as exc:
            raise ApiError(
                "A rule for this target already exists. Delete it first.", "duplicate", 409
            ) from exc


class AdminPayoutViewSet(mixins.ListModelMixin, _Gated):
    serializer_class = PayoutSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "marketplace.payout.view",
        "create": "marketplace.payout.create",
        "propose": "marketplace.payout.create",
        "approve": "marketplace.payout.approve",
        "cancel": "marketplace.payout.approve",
        "retry": "marketplace.payout.approve",
        "refresh": "marketplace.payout.view",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        qs = Payout.objects.select_related("seller")
        status_ = self.request.query_params.get("status")
        if status_ in Payout.Status.values:
            qs = qs.filter(status=status_)
        return qs

    @extend_schema(
        parameters=[OpenApiParameter("status", str, enum=list(Payout.Status.values))],
    )
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().list(request, *args, **kwargs)

    def _one(self, pk: str | None) -> Payout:
        payout = Payout.objects.select_related("seller", "account").filter(pk=pk).first()
        if payout is None:
            raise ApiError("Payout not found.", "not_found", 404)
        return payout

    @extend_schema(request=None, responses={201: PayoutSerializer(many=True)})
    @action(detail=False, methods=["post"], pagination_class=None)
    def propose(self, request: Request) -> Response:
        """Propose a RazorpayX payout for each seller whose available balance reaches the
        minimum (and who has no payout in progress)."""
        try:
            out = payouts.propose(request.user)
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(out, many=True).data, status=201)

    @extend_schema(request=PayoutIdsSerializer, responses={200: PayoutSerializer(many=True)})
    @action(detail=False, methods=["post"], pagination_class=None)
    def approve(self, request: Request) -> Response:
        """Approve proposed payouts; each is then sent to RazorpayX."""
        data = PayoutIdsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            out = payouts.approve(request.user, data.validated_data["ids"])
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(out, many=True).data)

    @extend_schema(request=None, responses={200: PayoutSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: str | None = None) -> Response:
        try:
            payout = payouts.cancel(request.user, self._one(pk))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(payout).data)

    @extend_schema(request=None, responses={200: PayoutSerializer})
    @action(detail=True, methods=["post"])
    def retry(self, request: Request, pk: str | None = None) -> Response:
        try:
            payout = payouts.retry(request.user, self._one(pk))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(payout).data)

    @extend_schema(request=None, responses={200: PayoutSerializer})
    @action(detail=True, methods=["post"])
    def refresh(self, request: Request, pk: str | None = None) -> Response:
        """Ask RazorpayX for the payout's current status."""
        try:
            payout = payouts.refresh(self._one(pk))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(payout).data)

    @extend_schema(request=PayoutWriteSerializer, responses={201: PayoutSerializer})
    def create(self, request: Request) -> Response:
        data = PayoutWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        seller = Seller.objects.filter(pk=data.validated_data["seller"]).first()
        if seller is None:
            raise ApiError("Seller not found.", "not_found", 404)
        try:
            payout = services.create_payout(request.user, seller, _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(PayoutSerializer(payout).data, status=201)


class AdminSellerOrderViewSet(mixins.ListModelMixin, _Gated):
    serializer_class = SellerOrderSerializer
    pagination_class = SmallPagePagination
    action_permissions: ClassVar[dict[str, str]] = {"list": "orders.order.view"}

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return SellerOrder.objects.select_related("order", "seller", "shipment").prefetch_related(
            "order__lines"
        )


class ZoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShippingZone
        fields = ["id", "name", "pin_prefixes", "states", "rate", "free_above", "position"]


class ZoneWriteSerializer(serializers.Serializer):
    name = serializers.CharField(allow_blank=True)
    pin_prefixes = serializers.ListField(child=serializers.CharField(), required=False)
    states = serializers.ListField(child=serializers.CharField(), required=False)
    rate = serializers.CharField()
    free_above = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class ShippingZoneViewSet(mixins.ListModelMixin, TenantAdminModelViewSet):
    """Logistics (available to every store, marketplace or not)."""

    serializer_class = ZoneSerializer
    pagination_class = None
    action_permissions: ClassVar[dict[str, str]] = {
        "list": "orders.settings.manage_settings",
        "create": "orders.settings.manage_settings",
        "partial_update": "orders.settings.manage_settings",
        "destroy": "orders.settings.manage_settings",
    }

    def get_queryset(self):  # type: ignore[no-untyped-def]
        return ShippingZone.objects.all()

    @extend_schema(request=ZoneWriteSerializer, responses={201: ZoneSerializer})
    def create(self, request: Request) -> Response:
        try:
            z = services.save_zone(request.user, None, _body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(ZoneSerializer(z).data, status=201)

    @extend_schema(request=ZoneWriteSerializer, responses={200: ZoneSerializer})
    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        z = self.get_object()
        try:
            z = services.save_zone(request.user, z, {**ZoneSerializer(z).data, **_body(request)})
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(ZoneSerializer(z).data)

    @extend_schema(responses={204: None})
    def destroy(self, request: Request, pk: str | None = None) -> Response:
        self.get_object().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ShippingLabelView(TenantAdminAPIView):
    def get_permissions(self):  # type: ignore[no-untyped-def]
        return [*super().get_permissions(), HasPermission("orders.order.view")()]

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    def get(self, request: Request, order_id: str, shipment_id: str) -> HttpResponse:
        shipment = (
            Shipment.objects.filter(pk=shipment_id, order_id=order_id)
            .select_related("order")
            .first()
        )
        if shipment is None:
            raise ApiError("Shipment not found.", "not_found", 404)
        so = SellerOrder.objects.filter(shipment=shipment).select_related("seller").first()
        return _pdf(
            shipping_label_pdf(
                shipment, request.user.tenant.name, so.seller.pickup_address if so else None
            ),
            f"label-{shipment.number}.pdf",
        )


# ---------------------------------------------------------------------------
# Storefront (public + customer)
# ---------------------------------------------------------------------------
class MarketplaceInfoSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class PublicSellerSerializer(serializers.Serializer):
    slug = serializers.CharField()
    display_name = serializers.CharField()
    description = serializers.CharField()
    city = serializers.CharField()
    rating = RatingSerializer()
    since = serializers.DateTimeField()


class _Public(StoreAPIView):
    authentication_classes: ClassVar[list] = []
    permission_classes: ClassVar[list] = [permissions.AllowAny]


class MarketplaceInfoView(_Public):
    @extend_schema(responses={200: MarketplaceInfoSerializer})
    def get(self, request: Request) -> Response:
        return Response({"enabled": services.marketplace_active()})


class SellerApplyView(_Public):
    @extend_schema(request=ApplicationSerializer, responses={201: ApplicationResultSerializer})
    def post(self, request: Request) -> Response:
        ApplicationSerializer(data=request.data).is_valid(raise_exception=True)
        try:
            services.apply(_body(request))
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(
            {
                "status": "pending",
                "message": "Thanks! We will review your application and email you.",
            },
            status=201,
        )


class PublicSellerView(_Public):
    @extend_schema(responses={200: PublicSellerSerializer})
    def get(self, request: Request, slug: str) -> Response:
        _gate()
        seller = Seller.objects.filter(slug=slug, status=Seller.Status.APPROVED).first()
        if seller is None:
            raise ApiError("Seller not found.", "not_found", 404)
        return Response(
            PublicSellerSerializer(
                {
                    "slug": seller.slug,
                    "display_name": seller.display_name,
                    "description": seller.description,
                    "city": (seller.pickup_address or {}).get("city", ""),
                    "rating": services.seller_rating(seller),
                    "since": seller.approved_at,
                }
            ).data
        )


class SellerReviewWriteSerializer(serializers.Serializer):
    seller_order = serializers.UUIDField()
    rating = serializers.IntegerField()
    body = serializers.CharField(required=False, allow_blank=True)


class CustomerSellerReviewView(StoreAPIView):
    @extend_schema(request=SellerReviewWriteSerializer, responses={201: None})
    def post(self, request: Request) -> Response:
        _gate()
        data = SellerReviewWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        so = SellerOrder.objects.filter(
            pk=data.validated_data["seller_order"], order__customer=request.user
        ).first()
        if so is None:
            raise ApiError("Not found.", "not_found", 404)
        try:
            services.review_seller(
                request.user, so, data.validated_data["rating"], data.validated_data.get("body", "")
            )
        except services.MarketplaceError as exc:
            _raise(exc)
        return Response(status=201)
